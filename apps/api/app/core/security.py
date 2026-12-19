"""Security primitives (docs/security.md §2): passwords, tokens, TOTP, QR codes, field encryption.

Pure functions with no FastAPI or database access; services compose them. Never log their
inputs or outputs: they are passwords, raw tokens, TOTP secrets and plaintexts.
"""

import base64
import gzip
import hashlib
import hmac
import secrets
import threading
import unicodedata
from datetime import UTC, datetime
from functools import cache, lru_cache
from importlib import resources
from typing import Final
from uuid import UUID

import pyotp
import segno
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

# --- passwords ------------------------------------------------------------------------------

MIN_PASSWORD_LENGTH: Final = 12
MAX_PASSWORD_LENGTH: Final = 128
MIN_EMAIL_PART_LENGTH: Final = 4  # shorter local parts ("al") would reject too much
# Each argon2 hash takes 64 MiB and releases the GIL: without a cap, a burst of logins across
# the 40-thread pool would need ~2.5 GB per worker (the API container has 400 MB).
MAX_CONCURRENT_HASHES: Final = 2

# argon2id with argon2-cffi's defaults: RFC 9106 "low memory" profile (t=3, m=64 MiB, p=4).
_hasher = PasswordHasher()
_hash_slots = threading.BoundedSemaphore(MAX_CONCURRENT_HASHES)


@cache
def _dummy_hash() -> str:
    """Verified when there is no stored hash, so unknown users cost the same (no enumeration)."""
    return _hasher.hash(secrets.token_urlsafe(16))


@cache
def _common_passwords() -> frozenset[str]:
    data = resources.files("app.core.data").joinpath("common_passwords.txt.gz").read_bytes()
    return frozenset(filter(None, gzip.decompress(data).decode("ascii").splitlines()))


def _normalise(text: str) -> str:
    """Compare passwords as people type them: compatibility forms folded, case ignored."""
    return unicodedata.normalize("NFKC", text).strip().casefold()


def _is_encodable(text: str) -> bool:
    try:
        text.encode()
    except UnicodeEncodeError:  # lone surrogates, e.g. "\\ud800" from a JSON body
        return False
    return True


def _resembles_email(folded: str, email: str) -> bool:
    address = _normalise(email)
    local = address.split("@", 1)[0]
    if folded in {address, local}:
        return True
    return len(local) >= MIN_EMAIL_PART_LENGTH and local in folded


def password_problems(password: str, *, email: str | None = None) -> list[str]:
    """Why `password` is not acceptable (empty list: it is). Codes for the API error `field`.

    Rules: 12-128 characters, valid Unicode, not a single repeated character, not in the bundled
    common-password list (compared after NFKC + case folding), and not the account email,
    its local part, or containing a local part of 4+ characters.
    """
    if not _is_encodable(password):
        return ["invalid_characters"]
    problems: list[str] = []
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append("too_short")
    if len(password) > MAX_PASSWORD_LENGTH:
        problems.append("too_long")
    folded = _normalise(password)
    if folded in _common_passwords() or len(set(folded)) <= 1:
        problems.append("too_common")
    if email and _resembles_email(folded, email):
        problems.append("matches_email")
    return problems


def hash_password(password: str) -> str:
    """argon2id hash (PHC string) of the password as typed (not normalised).

    Callers must check `password_problems` first. Blocking (~80 ms, 64 MiB): call it from a
    sync endpoint or a worker thread, never directly inside `async def`.
    """
    if len(password) > MAX_PASSWORD_LENGTH or not _is_encodable(password):
        raise ValueError("invalid password")  # bound the cost; never echo the value
    with _hash_slots:
        return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """True if `password` matches. With no hash (unknown user, demo user) or an unusable
    password it still spends one verification and returns False, so the time does not reveal
    whether the account exists. Blocking: same rules as `hash_password`."""
    usable = len(password) <= MAX_PASSWORD_LENGTH and _is_encodable(password)
    candidate = password if usable else secrets.token_urlsafe(16)
    with _hash_slots:
        try:
            matched = _hasher.verify(password_hash or _dummy_hash(), candidate)
        except VerificationError, InvalidHashError:  # VerifyMismatchError included
            return False
    return matched and usable and bool(password_hash)


def password_needs_rehash(password_hash: str) -> bool:
    """True when the hash uses weaker parameters than the current ones. Call after a
    successful `verify_password` (login upgrades the stored hash)."""
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return False


# --- opaque tokens (sessions, email links, portal links, CSRF) --------------------------------

TOKEN_BYTES: Final = 32  # 256 bits


def hash_token(raw: str) -> bytes:
    """SHA-256 of a raw token: the only form stored (`token_hash`, 32 bytes).

    Never raises: malformed input (even lone surrogates) just hashes to a value no stored token
    has. Validate token shape at the API boundary as well.
    """
    return hashlib.sha256(raw.encode("utf-8", "surrogatepass")).digest()


def new_token() -> tuple[str, bytes]:
    """(raw URL-safe 256-bit token for the client, its SHA-256 for the database)."""
    raw = secrets.token_urlsafe(TOKEN_BYTES)
    return raw, hash_token(raw)


def constant_time_equals(left: str | bytes, right: str | bytes) -> bool:
    """Compare secrets without leaking the matching prefix length through timing."""
    left_bytes = left.encode("utf-8", "surrogatepass") if isinstance(left, str) else left
    right_bytes = right.encode("utf-8", "surrogatepass") if isinstance(right, str) else right
    return hmac.compare_digest(left_bytes, right_bytes)


# --- TOTP (RFC 6238: SHA-1, 6 digits, 30 s, ±1 step) -------------------------------------------

TOTP_ISSUER: Final = "ClientFlow"
TOTP_DIGITS: Final = 6
TOTP_PERIOD_SECONDS: Final = 30
TOTP_VALID_WINDOW: Final = 1  # accept the previous and next step (clock drift)
_TOTP_SECRET_LENGTH: Final = 32  # base32 characters = 160 bits (RFC 4226 recommendation)


def _totp(secret: str) -> pyotp.TOTP:
    return pyotp.TOTP(secret, digits=TOTP_DIGITS, interval=TOTP_PERIOD_SECONDS)


def new_totp_secret() -> str:
    """A random base32 TOTP secret (160 bits). Store it only through `encrypt_field`."""
    return pyotp.random_base32(length=_TOTP_SECRET_LENGTH)


def totp_provisioning_uri(secret: str, account_name: str) -> str:
    """`otpauth://totp/...` for authenticator apps. Contains the secret: never log or cache."""
    return _totp(secret).provisioning_uri(name=account_name, issuer_name=TOTP_ISSUER)


def verify_totp(secret: str, code: str, *, at: datetime | None = None) -> int | None:
    """The time step `code` is valid for (within ±1 step of `at`, default now), else None.

    Replay protection is the caller's job: accept the code only if the returned step is newer
    than the last step used, with an atomic conditional UPDATE (T2.5).
    """
    if at is not None and at.tzinfo is None:
        raise ValueError("at must be timezone-aware")
    code = code.strip().replace(" ", "")
    if len(code) != TOTP_DIGITS or not (code.isascii() and code.isdigit()):
        return None
    totp = _totp(secret)
    current = totp.timecode(at or datetime.now(UTC))
    matched = None
    # Check every step in the window (no early exit) so timing does not reveal which matched.
    for step in range(current - TOTP_VALID_WINDOW, current + TOTP_VALID_WINDOW + 1):
        if constant_time_equals(totp.generate_otp(step), code):
            matched = step
    return matched


def qr_svg_data_uri(data: str) -> str:
    """An SVG QR code as a `data:` URI for an <img>: no external request, no frontend library.

    For the TOTP URI it carries the secret: serve it with `Cache-Control: no-store`, never log
    it, and only while MFA is not yet enabled.
    """
    qr = segno.make(data, error="m", micro=False)
    svg: str = qr.svg_data_uri(scale=4, border=2)
    return svg


# --- MFA recovery codes -----------------------------------------------------------------------
_RECOVERY_CODE_BYTES: Final = 10  # 80 bits: too many to brute-force from a stolen hash
_RECOVERY_CODE_GROUP: Final = 4
# Only local/test may run without SECRET_KEY (production requires it, config.py).
_DEV_RECOVERY_SEED: Final = b"clientflow-local-recovery-codes"


def new_recovery_code() -> str:
    """A single-use code to write down, e.g. `k3vq-8m2a-...` (16 base32 characters)."""
    raw = base64.b32encode(secrets.token_bytes(_RECOVERY_CODE_BYTES)).decode().lower()
    return "-".join(
        raw[start : start + _RECOVERY_CODE_GROUP]
        for start in range(0, len(raw), _RECOVERY_CODE_GROUP)
    )


def portal_token(message_id: UUID) -> str:
    """The portal link token of one outbox email: HMAC-SHA256 under a key derived from
    `SECRET_KEY`, in the shape of `new_token()`. The email task rebuilds it from the row's id,
    so the raw token is never stored; a stolen database alone cannot produce it. Rotating
    `SECRET_KEY` makes queued emails unsendable (their link no longer matches).
    """
    secret = get_settings().secret_key
    seed = secret.get_secret_value().encode() if secret is not None else _DEV_RECOVERY_SEED
    key = hmac.new(seed, b"clientflow:portal-link:v1", hashlib.sha256).digest()
    digest = hmac.new(key, message_id.bytes, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def hash_recovery_code(typed: str) -> bytes:
    """HMAC-SHA256 under a key derived from `SECRET_KEY`, so a stolen database alone cannot be
    used to test guesses. Case, spaces and hyphens do not matter. Rotating `SECRET_KEY`
    invalidates every stored code.
    """
    secret = get_settings().secret_key
    seed = secret.get_secret_value().encode() if secret is not None else _DEV_RECOVERY_SEED
    key = hmac.new(seed, b"clientflow:recovery-code:v1", hashlib.sha256).digest()
    normalised = "".join(typed.split()).replace("-", "").casefold()
    return hmac.new(key, normalised.encode(errors="surrogatepass"), hashlib.sha256).digest()


# --- field encryption -------------------------------------------------------------------------
# Fernet (AES-128-CBC + HMAC-SHA256, encrypt-then-MAC; tech-stack.md). AES-128 is NIST-approved
# and Fernet manages IVs and authentication for us; a hand-rolled AES-256-GCM format would add
# nonce handling for no practical gain on TOTP secrets. Key rotation (MultiFernet with a
# previous key + re-encrypt task) is a tracked follow-up.


class FieldEncryptionNotConfiguredError(RuntimeError):
    """FIELD_ENCRYPTION_KEY is unset (allowed in local/test until something needs it)."""


class DecryptionError(ValueError):
    """The ciphertext was not produced with the current key, or was modified."""


@lru_cache(maxsize=1)
def _fernet(key: str) -> Fernet:
    return Fernet(key.encode())


def _current_fernet() -> Fernet:
    key = get_settings().field_encryption_key
    if key is None:
        raise FieldEncryptionNotConfiguredError("FIELD_ENCRYPTION_KEY is not set")
    return _fernet(key.get_secret_value())


def encrypt_field(plaintext: str) -> bytes:
    """Fernet token (bytes) for a `*_enc` column, e.g. `users.mfa_secret_enc`."""
    return _current_fernet().encrypt(plaintext.encode())


def decrypt_field(token: bytes) -> str:
    try:
        return _current_fernet().decrypt(token).decode()
    except InvalidToken:
        raise DecryptionError("cannot decrypt field") from None


def new_field_encryption_key() -> str:
    """A fresh Fernet key (for `.env` setup and tests)."""
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
