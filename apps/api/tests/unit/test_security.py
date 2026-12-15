"""app/core/security.py (T2.1): passwords, tokens, TOTP, QR, field encryption."""

import base64
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, unquote, urlparse

import pyotp
import pytest
from argon2 import PasswordHasher
from cryptography.fernet import Fernet

from app.core import security
from app.core.config import get_settings
from app.core.security import (
    MAX_PASSWORD_LENGTH,
    DecryptionError,
    FieldEncryptionNotConfiguredError,
    constant_time_equals,
    decrypt_field,
    encrypt_field,
    hash_password,
    hash_recovery_code,
    hash_token,
    new_field_encryption_key,
    new_recovery_code,
    new_token,
    new_totp_secret,
    password_needs_rehash,
    password_problems,
    qr_svg_data_uri,
    totp_provisioning_uri,
    verify_password,
    verify_totp,
)

STRONG = "correct horse battery staple"


class SpyHasher:
    """Wraps the real PasswordHasher (its attributes cannot be patched) and records calls."""

    def __init__(self, real: PasswordHasher) -> None:
        self.real = real
        self.verified: list[str] = []

    def verify(self, hash_: str, password: str) -> bool:
        self.verified.append(hash_)
        return self.real.verify(hash_, password)

    def hash(self, password: str) -> str:
        return self.real.hash(password)

    def check_needs_rehash(self, hash_: str) -> bool:
        return self.real.check_needs_rehash(hash_)


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> SpyHasher:
    security._dummy_hash()
    wrapper = SpyHasher(security._hasher)
    monkeypatch.setattr(security, "_hasher", wrapper)
    return wrapper


# --- passwords ------------------------------------------------------------------------------


def test_hash_is_argon2id_salted_and_verifies() -> None:
    first, second = hash_password(STRONG), hash_password(STRONG)

    assert first.startswith("$argon2id$")
    assert first != second  # random salt
    assert verify_password(first, STRONG)
    assert not verify_password(first, STRONG + "!")
    assert not password_needs_rehash(first)


@pytest.mark.parametrize("stored", [None, "", "not-a-hash", "$argon2id$v=19$broken"])
def test_verify_is_false_for_missing_or_corrupt_hashes(stored: str | None) -> None:
    assert verify_password(stored, STRONG) is False


@pytest.mark.parametrize("stored", [None, ""])
def test_missing_hash_still_runs_one_verification(stored: str | None, spy: SpyHasher) -> None:
    assert verify_password(stored, STRONG) is False
    assert spy.verified == [security._dummy_hash()]


@pytest.mark.parametrize("password", ["x" * (MAX_PASSWORD_LENGTH + 1), "a\ud800" * 7])
def test_unusable_passwords_still_cost_a_verification(password: str, spy: SpyHasher) -> None:
    stored = spy.real.hash(STRONG)

    assert verify_password(stored, password) is False
    assert spy.verified == [stored]


def test_weaker_parameters_need_rehash() -> None:
    weak = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(STRONG)

    assert verify_password(weak, STRONG)
    assert password_needs_rehash(weak)


@pytest.mark.parametrize("password", ["x" * (MAX_PASSWORD_LENGTH + 1), "lone \ud800 surrogate"])
def test_unusable_passwords_are_refused_without_echoing_them(password: str) -> None:
    with pytest.raises(ValueError, match="invalid password") as caught:
        hash_password(password)
    assert password not in str(caught.value)


def test_corrupt_hash_never_needs_rehash() -> None:
    assert password_needs_rehash("not-a-hash") is False


def test_hashing_concurrency_is_capped(spy: SpyHasher, monkeypatch: pytest.MonkeyPatch) -> None:
    active = 0
    peak = 0
    lock = threading.Lock()

    def slow_hash(password: str) -> str:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.02)
        with lock:
            active -= 1
        return "$argon2id$fake"

    monkeypatch.setattr(spy, "hash", slow_hash)
    threads = [threading.Thread(target=hash_password, args=(STRONG,)) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert peak == security.MAX_CONCURRENT_HASHES


@pytest.mark.parametrize(
    ("password", "email", "expected"),
    [
        (STRONG, None, []),
        ("ab" * 64, None, []),
        ("xq7!zk", None, ["too_short"]),
        ("ab" * 64 + "c", None, ["too_long"]),
        ("UnBelievable", None, ["too_common"]),  # in the bundled list (case-folded), 12 chars
        ("password", None, ["too_short", "too_common"]),
        ("password1234", None, ["too_common"]),  # from the 12+ character list
        ("aaaaaaaaaaaaaa", None, ["too_common"]),  # one repeated character
        (
            "\uff35\uff4e\uff42\uff45\uff4c\uff49\uff45\uff56\uff41\uff42\uff4c\uff45",
            None,
            ["too_common"],
        ),  # fullwidth
        ("ana.smith.2024!", "Ana.Smith@example.com", ["matches_email"]),  # contains local part
        ("al-is-my-long-passphrase", "al@example.com", []),  # local part too short to match
        ("bad \ud800 surrogate here", None, ["invalid_characters"]),
        ("ANA.SMITH.ACCOUNTS", "ana.smith.accounts@example.com", ["matches_email"]),
        (" ana.smith@example.com ", "Ana.Smith@example.com", ["matches_email"]),
    ],
)
def test_password_problems(password: str, email: str | None, expected: list[str]) -> None:
    assert password_problems(password, email=email) == expected


def test_common_list_is_bundled_and_complete() -> None:
    common = security._common_passwords()
    assert len(common) >= 9_900
    assert {"password", "qwerty", "123456"} <= common


# --- tokens ---------------------------------------------------------------------------------


def test_new_token_is_256_bit_urlsafe_and_hashed() -> None:
    raw, digest = new_token()

    assert len(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))) == 32
    assert set(raw) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
    assert digest == hash_token(raw)
    assert len(digest) == 32  # fits the octet_length(token_hash) = 32 CHECK
    assert new_token()[0] != raw


def test_hash_token_never_raises_on_malformed_input() -> None:
    assert len(hash_token("\ud800")) == 32
    assert hash_token("\ud800") != hash_token("")


def test_constant_time_equals() -> None:
    assert constant_time_equals("abc", "abc")
    assert constant_time_equals(b"abc", "abc")
    assert not constant_time_equals("abc", "abd")
    assert not constant_time_equals("abc", "abcd")


# --- TOTP -----------------------------------------------------------------------------------

NOW = datetime(2026, 12, 15, 12, 0, 10, tzinfo=UTC)


def _code(secret: str, at: datetime) -> str:
    return pyotp.TOTP(secret).at(at)


def test_totp_secret_is_160_bit_base32() -> None:
    secret = new_totp_secret()
    assert len(secret) == 32
    assert len(base64.b32decode(secret)) == 20


def test_totp_accepts_current_and_adjacent_steps_only() -> None:
    secret = new_totp_secret()
    step = pyotp.TOTP(secret).timecode(NOW)

    assert verify_totp(secret, _code(secret, NOW), at=NOW) == step
    assert verify_totp(secret, _code(secret, NOW - timedelta(seconds=30)), at=NOW) == step - 1
    assert verify_totp(secret, _code(secret, NOW + timedelta(seconds=30)), at=NOW) == step + 1
    assert verify_totp(secret, _code(secret, NOW - timedelta(seconds=60)), at=NOW) is None
    assert verify_totp(secret, _code(secret, NOW + timedelta(seconds=60)), at=NOW) is None


@pytest.mark.parametrize(
    "code", ["", "12345", "1234567", "abcdef", "12 34 5x", "\uff11\uff12\uff13\uff14\uff15\uff16"]
)
def test_totp_rejects_malformed_codes(code: str) -> None:
    assert verify_totp(new_totp_secret(), code, at=NOW) is None


def test_totp_tolerates_spaces_from_copy_paste() -> None:
    secret = new_totp_secret()
    code = _code(secret, NOW)
    assert verify_totp(secret, f" {code[:3]} {code[3:]} ", at=NOW) is not None


def test_totp_rejects_naive_datetimes() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        verify_totp(new_totp_secret(), "123456", at=datetime(2026, 12, 15, 12))  # noqa: DTZ001


def test_totp_defaults_to_now() -> None:
    secret = new_totp_secret()
    assert verify_totp(secret, pyotp.TOTP(secret).now()) is not None


def test_provisioning_uri_names_issuer_and_account() -> None:
    secret = new_totp_secret()
    uri = urlparse(totp_provisioning_uri(secret, "ana@example.com"))
    query = parse_qs(uri.query)

    assert (uri.scheme, uri.netloc) == ("otpauth", "totp")
    assert uri.path == "/ClientFlow:ana%40example.com"
    assert query["secret"] == [secret]
    assert query["issuer"] == ["ClientFlow"]


def test_qr_is_an_inline_svg_data_uri_without_links_or_scripts() -> None:
    uri = qr_svg_data_uri(totp_provisioning_uri(new_totp_secret(), "ana@example.com"))

    assert uri.startswith("data:image/svg+xml")
    svg = unquote(uri.split(",", 1)[1])
    assert svg.lstrip().startswith("<svg") or svg.lstrip().startswith("<?xml")
    for forbidden in ("<script", "href", "<image", "<foreignobject", "otpauth"):
        assert forbidden not in svg.lower()


# --- field encryption -----------------------------------------------------------------------


@pytest.fixture
def encryption_key(monkeypatch: pytest.MonkeyPatch) -> str:
    key = new_field_encryption_key()
    monkeypatch.setenv("FIELD_ENCRYPTION_KEY", key)
    get_settings.cache_clear()
    return key


@pytest.mark.usefixtures("encryption_key")
def test_encrypt_round_trips_and_hides_plaintext() -> None:
    secret = new_totp_secret()

    token = encrypt_field(secret)

    assert isinstance(token, bytes)
    assert secret.encode() not in token
    assert encrypt_field(secret) != token  # random IV
    assert decrypt_field(token) == secret


def test_new_key_is_a_valid_fernet_key(encryption_key: str) -> None:
    Fernet(encryption_key.encode())


@pytest.mark.usefixtures("encryption_key")
def test_tampered_or_foreign_ciphertext_is_rejected() -> None:
    token = bytearray(encrypt_field("secret"))
    token[-5] ^= 1
    foreign = Fernet(Fernet.generate_key()).encrypt(b"secret")

    with pytest.raises(DecryptionError):
        decrypt_field(bytes(token))
    with pytest.raises(DecryptionError) as caught:
        decrypt_field(foreign)
    assert caught.value.__cause__ is None


def test_encryption_requires_a_configured_key() -> None:
    with pytest.raises(FieldEncryptionNotConfiguredError):
        encrypt_field("secret")


def test_recovery_codes_are_random_and_easy_to_type() -> None:
    codes = {new_recovery_code() for _ in range(50)}

    assert len(codes) == 50
    for code in codes:
        assert re.fullmatch(r"[a-z2-7]{4}(-[a-z2-7]{4}){3}", code)  # 80 bits


@pytest.mark.parametrize(
    "typed", ["abcd-efgh-ijkl-mnop", "ABCDEFGHIJKLMNOP", "  abcd efgh ijkl mnop  "]
)
def test_a_recovery_code_hashes_the_same_however_it_is_typed(typed: str) -> None:
    assert hash_recovery_code(typed) == hash_recovery_code("abcd-efgh-ijkl-mnop")


def test_recovery_code_hashes_need_the_server_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stolen database alone is not enough to test guesses against them."""
    code = "abcd-efgh-ijkl-mnop"
    monkeypatch.setenv("SECRET_KEY", "a" * 64)
    get_settings.cache_clear()
    first = hash_recovery_code(code)
    monkeypatch.setenv("SECRET_KEY", "b" * 64)
    get_settings.cache_clear()

    assert hash_recovery_code(code) != first
    assert first != hash_token("abcdefghijklmnop")
    assert len(first) == 32
