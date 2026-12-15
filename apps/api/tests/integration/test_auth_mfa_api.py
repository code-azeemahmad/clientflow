"""`/auth/mfa/*`: enrolment, verification, replay, recovery codes and lockout. Real database
(app role, RLS) and Valkey."""

import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from functools import cache
from uuid import UUID

import pyotp
import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from freezegun import freeze_time
from httpx import Response
from sqlalchemy import Connection, select, update

from app.core.config import get_settings
from app.core.db import system_session, tenant_session
from app.core.security import (
    decrypt_field,
    hash_password,
    hash_recovery_code,
    hash_token,
    new_field_encryption_key,
)
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.auth import lockout, sessions
from app.modules.auth.emails import AuthEmailKind
from app.modules.auth.models import MfaRecoveryCode, User
from app.workers.tasks import emails as email_tasks
from tests.factories import make_firm, make_staff
from tests.support import csrf_browser

LOGIN = "/api/v1/auth/login"
ENROLL = "/api/v1/auth/mfa/enroll"
VERIFY = "/api/v1/auth/mfa/verify"
RECOVER = "/api/v1/auth/mfa/recover"
ME = "/api/v1/auth/me"
PASSWORD = "correct horse battery staple"  # noqa: S105  # test value
EMAIL = "sarah@example.com"


@cache
def _password_hash() -> str:
    return hash_password(PASSWORD)


@pytest.fixture(autouse=True)
def encryption_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIELD_ENCRYPTION_KEY", new_field_encryption_key())
    get_settings.cache_clear()


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    return create_app()


@pytest.fixture
def firm_id(db: Connection) -> UUID:
    return make_firm()


def _staff(firm_id: UUID, email: str = EMAIL) -> UUID:
    return make_staff(
        firm_id,
        email=email,
        password_hash=_password_hash(),
        email_verified_at=datetime.now(UTC),
    )


@pytest.fixture
def user_id(firm_id: UUID) -> UUID:
    return _staff(firm_id)


def _login(browser: TestClient, email: str = EMAIL) -> None:
    response = browser.post(LOGIN, json={"email": email, "password": PASSWORD})
    assert response.status_code == 200
    browser.headers["X-CSRF-Token"] = browser.cookies["cf_csrf"]


def _signed_in(app: FastAPI, email: str = EMAIL, ip: str = "203.0.113.5") -> TestClient:
    browser = csrf_browser(app, ip=ip)
    _login(browser, email)
    return browser


@pytest.fixture
def api(app: FastAPI, user_id: UUID) -> Iterator[TestClient]:
    with _signed_in(app) as browser:
        yield browser


def _secret(response: Response) -> str:
    found = re.search(r"secret=([A-Z2-7]{32})", response.json()["otpauth_uri"])
    assert found is not None
    return found.group(1)


def _code(secret: str, at: datetime | None = None) -> str:
    return pyotp.TOTP(secret).at(at or datetime.now(UTC))


def _post_code(browser: TestClient, path: str, code: str) -> Response:
    response = browser.post(path, json={"code": code})
    if response.is_success:  # the session token and CSRF cookie are rotated
        browser.headers["X-CSRF-Token"] = browser.cookies["cf_csrf"]
    return response


def _enrolled(app: FastAPI) -> tuple[str, list[str]]:
    """Enrols the user; returns the TOTP secret and the recovery codes."""
    browser = _signed_in(app)
    secret = _secret(browser.post(ENROLL))
    response = _post_code(browser, VERIFY, _code(secret))
    assert response.status_code == 200
    return secret, response.json()["recovery_codes"]


def _later(seconds: int = 90) -> datetime:
    """Past the steps already used, so the next code is new."""
    return datetime.now(UTC) + timedelta(seconds=seconds)


def _user() -> User:
    with system_session() as db:
        return db.execute(select(User).where(User.email == EMAIL)).scalar_one()


def _actions(firm_id: UUID) -> list[str]:
    with tenant_session(firm_id) as db:
        return list(db.execute(select(AuditEvent.action).order_by(AuditEvent.id)).scalars())


def _lock_reasons(firm_id: UUID) -> list[str]:
    with tenant_session(firm_id) as db:
        rows = db.execute(
            select(AuditEvent.metadata_)
            .where(AuditEvent.action == "auth.account_locked")
            .order_by(AuditEvent.id)
        ).scalars()
        return [row["reason"] for row in rows]


def _locked_for() -> timedelta:
    locked_until = _user().locked_until
    assert locked_until is not None
    return locked_until - datetime.now(UTC)


def _unlock(valkey_client: redis.Redis) -> None:
    """Ends the lock and empties every window but the daily one, as if hours had passed."""
    with system_session() as db:
        db.execute(update(User).values(locked_until=None))
    for scope in ("auth.mfa_account", "auth.mfa_failure", "auth.login_failure"):
        for key in valkey_client.scan_iter(f"rl:{scope}:*"):
            valkey_client.delete(key)


def _app_base() -> str:
    return str(get_settings().app_base_url).rstrip("/")


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[object, ...]]:
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(email_tasks, "enqueue_auth_email", lambda *args: calls.append(args))
    return calls


def _field_error(response: Response) -> tuple[int, str, str]:
    error = response.json()["errors"][0]
    return response.status_code, error["field"], error["code"]


INCORRECT = (422, "code", "incorrect")


def _is_signed_in(browser: TestClient) -> bool:
    return browser.get(ME).status_code == 200


# --- enrolment -----------------------------------------------------------------------------------


def test_enroll_returns_the_secret_once_and_stores_it_encrypted(api: TestClient) -> None:
    response = api.post(ENROLL)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["otpauth_uri"].startswith("otpauth://totp/ClientFlow:sarah%40example.com?")
    assert body["qr_svg"].startswith("data:image/svg+xml")
    user = _user()
    assert user.mfa_secret_enc is not None
    assert _secret(response).encode() not in user.mfa_secret_enc
    assert decrypt_field(user.mfa_secret_enc) == _secret(response)
    assert user.mfa_enabled_at is None


def test_enrolling_again_replaces_the_pending_secret(api: TestClient) -> None:
    first = _secret(api.post(ENROLL))
    second = _secret(api.post(ENROLL))

    assert first != second
    assert _field_error(_post_code(api, VERIFY, _code(first))) == INCORRECT
    assert _post_code(api, VERIFY, _code(second)).status_code == 200


def test_an_enrolled_user_cannot_enroll_again(app: FastAPI, user_id: UUID) -> None:
    _enrolled(app)

    response = _signed_in(app).post(ENROLL)

    assert response.status_code == 409
    assert "otpauth" not in response.text


# --- verification --------------------------------------------------------------------------------


def test_the_first_code_enables_mfa_and_gives_recovery_codes(
    api: TestClient, firm_id: UUID, user_id: UUID
) -> None:
    secret = _secret(api.post(ENROLL))
    old_token, old_csrf = api.cookies["cf_session"], api.cookies["cf_csrf"]

    response = _post_code(api, VERIFY, _code(secret))

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    codes = response.json()["recovery_codes"]
    assert len(set(codes)) == 10
    assert _user().mfa_enabled_at is not None
    with system_session() as db:
        stored = set(db.execute(select(MfaRecoveryCode.code_hash)).scalars())
    assert stored == {hash_recovery_code(code) for code in codes}
    assert _actions(firm_id)[-2:] == ["auth.mfa_enrolled", "auth.mfa_verified"]

    # The session now counts, under a new token: a copy of the old one is worthless.
    assert _is_signed_in(api)
    assert api.cookies["cf_session"] != old_token
    assert api.cookies["cf_csrf"] != old_csrf
    api.cookies.clear()
    api.cookies.set("cf_session", old_token)
    assert api.get(ME).json()["code"] == "unauthenticated"


def test_later_sign_ins_need_a_code_but_get_no_new_recovery_codes(
    app: FastAPI, user_id: UUID
) -> None:
    secret, _ = _enrolled(app)

    with freeze_time(_later()):
        browser = _signed_in(app)
        assert browser.get(ME).json()["code"] == "mfa_required"
        response = _post_code(browser, VERIFY, _code(secret))
        assert response.json() == {"recovery_codes": None}
        assert _is_signed_in(browser)


def test_a_wrong_code_is_recorded_and_changes_nothing(api: TestClient, firm_id: UUID) -> None:
    secret = _secret(api.post(ENROLL))
    wrong = f"{(int(_code(secret)) + 500_000) % 1_000_000:06d}"

    assert _field_error(_post_code(api, VERIFY, wrong)) == INCORRECT
    assert _actions(firm_id)[-1] == "auth.mfa_failed"
    assert _user().failed_login_count == 1
    assert _user().mfa_enabled_at is None
    assert api.get(ME).json()["code"] == "mfa_required"


def test_a_code_works_only_once(app: FastAPI, user_id: UUID) -> None:
    secret, _ = _enrolled(app)

    with freeze_time(_later()):
        code, previous = _code(secret), _code(secret, datetime.now(UTC) - timedelta(seconds=30))
        assert _post_code(_signed_in(app), VERIFY, code).status_code == 200
        second = _signed_in(app)
        assert _field_error(_post_code(second, VERIFY, code)) == INCORRECT
        # Nor does an older step still inside the clock-drift window.
        assert _field_error(_post_code(second, VERIFY, previous)) == INCORRECT


def test_verify_before_enrolling_is_a_conflict(api: TestClient) -> None:
    assert _post_code(api, VERIFY, "123456").status_code == 409


def test_a_verified_session_cannot_verify_again(api: TestClient) -> None:
    secret = _secret(api.post(ENROLL))
    _post_code(api, VERIFY, _code(secret))

    assert _post_code(api, VERIFY, _code(secret, _later())).status_code == 409


@pytest.mark.parametrize("body", [{}, {"code": "1" * 65}, {"code": "123456", "extra": 1}])
def test_verify_rejects_a_malformed_body(api: TestClient, body: dict[str, object]) -> None:
    assert api.post(VERIFY, json=body).status_code == 422


# --- recovery codes ------------------------------------------------------------------------------


def test_a_recovery_code_passes_mfa_once(app: FastAPI, firm_id: UUID, user_id: UUID) -> None:
    _, codes = _enrolled(app)
    browser = _signed_in(app)
    old_token = browser.cookies["cf_session"]

    response = _post_code(browser, RECOVER, codes[0].upper().replace("-", " "))

    assert response.status_code == 204
    assert _is_signed_in(browser)
    assert browser.cookies["cf_session"] != old_token
    assert _actions(firm_id)[-1] == "auth.mfa_recovery_code_used"
    again = _signed_in(app)
    assert _field_error(_post_code(again, RECOVER, codes[0])) == INCORRECT
    assert _post_code(again, RECOVER, codes[1]).status_code == 204


def test_another_users_recovery_code_does_not_work(
    app: FastAPI, firm_id: UUID, user_id: UUID
) -> None:
    _, codes = _enrolled(app)
    _staff(firm_id, "colleague@example.com")
    colleague = _signed_in(app, "colleague@example.com")
    secret = _secret(colleague.post(ENROLL))
    _post_code(colleague, VERIFY, _code(secret))

    with freeze_time(_later()):
        other = _signed_in(app, "colleague@example.com")
        assert _field_error(_post_code(other, RECOVER, codes[0])) == INCORRECT


def test_recovery_before_enrolling_is_a_conflict(api: TestClient) -> None:
    assert _post_code(api, RECOVER, "abcd-efgh-ijkl-mnop").status_code == 409


# --- guessing ------------------------------------------------------------------------------------


def test_wrong_codes_and_wrong_passwords_lock_the_account_together(
    app: FastAPI, firm_id: UUID, user_id: UUID
) -> None:
    secret, codes = _enrolled(app)
    browser = _signed_in(app)
    elsewhere = csrf_browser(app, ip="198.51.100.7")
    for _ in range(6):
        elsewhere.post(LOGIN, json={"email": EMAIL, "password": "not the password at all"})
    for _ in range(3):  # fewer than the 5 that lock by themselves
        assert _field_error(_post_code(browser, VERIFY, "000000x")) == INCORRECT
    assert _field_error(_post_code(browser, RECOVER, "nope")) == INCORRECT

    assert _user().locked_until is not None
    assert _lock_reasons(firm_id) == ["failures"]
    with freeze_time(_later()):
        response = _post_code(browser, VERIFY, _code(secret))
        assert response.status_code == 429
        assert int(response.headers["retry-after"]) > 0
    assert _post_code(browser, RECOVER, codes[0]).status_code == 429
    assert elsewhere.post(LOGIN, json={"email": EMAIL, "password": PASSWORD}).status_code == 401


def test_five_wrong_codes_lock_the_account_for_15_minutes(
    app: FastAPI, firm_id: UUID, user_id: UUID, queued: list[tuple[object, ...]]
) -> None:
    secret, _ = _enrolled(app)
    browser = _signed_in(app)
    for _ in range(3):
        assert _field_error(_post_code(browser, VERIFY, "000000x")) == INCORRECT
    assert _user().locked_until is None
    for _ in range(2):  # recovery codes count too
        assert _field_error(_post_code(browser, RECOVER, "nope")) == INCORRECT

    assert timedelta(minutes=14) < _locked_for() <= timedelta(minutes=15)
    assert _lock_reasons(firm_id) == ["mfa_window"]
    with freeze_time(_later()):
        assert _post_code(browser, VERIFY, _code(secret)).status_code == 429
    assert queued == []


def test_twenty_wrong_codes_in_a_day_lock_for_24_hours_and_email_the_user(
    app: FastAPI,
    firm_id: UUID,
    user_id: UUID,
    valkey_client: redis.Redis,
    queued: list[tuple[object, ...]],
) -> None:
    _enrolled(app)
    browser = _signed_in(app)
    for _ in range(19):
        _unlock(valkey_client)
        assert _field_error(_post_code(browser, VERIFY, "000000x")) == INCORRECT
    assert queued == []
    _unlock(valkey_client)

    assert _field_error(_post_code(browser, RECOVER, "nope")) == INCORRECT

    assert timedelta(hours=23, minutes=59) < _locked_for() <= timedelta(hours=24)
    assert _lock_reasons(firm_id)[-1] == "mfa_daily"
    assert queued == [
        (AuthEmailKind.MFA_FAILURES, EMAIL, {"link": f"{_app_base()}/reset"}),
    ]
    # Attempts while locked count for nothing, so no second email.
    assert _post_code(browser, VERIFY, "000000x").status_code == 429
    assert len(queued) == 1
    assert _lock_reasons(firm_id).count("mfa_daily") == 1


def test_a_demo_user_is_locked_but_not_emailed(
    app: FastAPI, user_id: UUID, valkey_client: redis.Redis, queued: list[tuple[object, ...]]
) -> None:
    _enrolled(app)
    with system_session() as db:
        db.execute(update(User).values(is_demo=True))
    browser = _signed_in(app)
    for _ in range(20):
        _unlock(valkey_client)
        _post_code(browser, VERIFY, "000000x")

    assert _locked_for() > timedelta(hours=23)
    assert queued == []


def test_reset_windows_forgets_the_counted_failures(
    app: FastAPI, firm_id: UUID, user_id: UUID, valkey_client: redis.Redis
) -> None:
    _enrolled(app)
    browser = _signed_in(app)
    for _ in range(19):
        _unlock(valkey_client)
        _post_code(browser, VERIFY, "000000x")
    _unlock(valkey_client)

    lockout.reset_windows(user_id)  # what password reset will do

    for _ in range(4):
        assert _field_error(_post_code(browser, VERIFY, "000000x")) == INCORRECT
    assert _user().locked_until is None
    assert "mfa_daily" not in _lock_reasons(firm_id)


def test_code_attempts_are_limited_per_account(app: FastAPI, user_id: UUID) -> None:
    secret, _ = _enrolled(app)  # one attempt

    def attempt(number: int) -> int:
        with freeze_time(_later(90 * number)):  # a new code each time
            browser = _signed_in(app, ip=f"198.51.100.{number}")  # not the login limit
            return _post_code(browser, VERIFY, _code(secret)).status_code

    assert [attempt(number) for number in range(1, 10)] == [200] * 9
    assert attempt(10) == 429


def test_a_right_code_works_again_once_the_lock_expires(app: FastAPI, user_id: UUID) -> None:
    secret, _ = _enrolled(app)
    browser = _signed_in(app)
    with system_session() as db:
        locked = datetime.now(UTC) + timedelta(minutes=15)
        db.execute(update(User).values(locked_until=locked, failed_login_count=10))

    assert _post_code(browser, VERIFY, _code(secret)).status_code == 429
    with freeze_time(datetime.now(UTC) + timedelta(minutes=16)):
        # A new sign-in: the first session is past its pre-MFA lifetime by now.
        fresh = _signed_in(app, ip="198.51.100.9")
        assert _post_code(fresh, VERIFY, _code(secret)).status_code == 200
    assert (_user().locked_until, _user().failed_login_count) == (None, 0)


def test_a_locked_account_cannot_start_enrolment(api: TestClient) -> None:
    with system_session() as db:
        db.execute(update(User).values(locked_until=datetime.now(UTC) + timedelta(minutes=15)))

    assert api.post(ENROLL).status_code == 429
    assert _user().mfa_secret_enc is None


def test_a_session_lost_mid_verification_does_not_use_up_the_code(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = _secret(api.post(ENROLL))
    monkeypatch.setattr(sessions, "rotate_after_mfa", lambda _db, _session_id: None)

    assert _post_code(api, VERIFY, _code(secret)).status_code == 401
    assert _user().mfa_last_totp_step is None
    assert _user().mfa_enabled_at is None


def test_mfa_calls_are_limited_per_ip(app: FastAPI, api: TestClient) -> None:
    assert [api.post(ENROLL).status_code for _ in range(30)] == [200] * 30

    response = api.post(ENROLL)

    assert response.status_code == 429
    assert int(response.headers["retry-after"]) > 0
    assert _signed_in(app, ip="198.51.100.7").post(ENROLL).status_code == 200


# --- pre-MFA session lifetime --------------------------------------------------------------------


def test_a_session_that_has_not_passed_mfa_ends_after_15_minutes(
    app: FastAPI, user_id: UUID
) -> None:
    secret, _ = _enrolled(app)
    start = datetime.now(UTC)
    browser = _signed_in(app)

    with freeze_time(start + timedelta(minutes=14)):
        assert browser.post(ENROLL).status_code == 409  # still signed in: already enrolled
    with freeze_time(start + timedelta(minutes=15, seconds=1)):
        assert _post_code(browser, VERIFY, _code(secret)).status_code == 401
    assert _user().mfa_last_totp_step is not None  # only the enrolment code was used


def test_activity_does_not_extend_the_pre_mfa_lifetime(app: FastAPI, user_id: UUID) -> None:
    _enrolled(app)
    start = datetime.now(UTC)
    browser = _signed_in(app)

    for minutes in (5, 10, 14):
        with freeze_time(start + timedelta(minutes=minutes)):
            assert browser.post(ENROLL).status_code == 409
    with freeze_time(start + timedelta(minutes=16)):
        assert browser.post(ENROLL).status_code == 401


def test_passing_mfa_lifts_the_15_minute_limit(app: FastAPI, user_id: UUID) -> None:
    start = datetime.now(UTC)
    browser = _signed_in(app)
    secret = _secret(browser.post(ENROLL))
    assert _post_code(browser, VERIFY, _code(secret)).status_code == 200

    with freeze_time(start + timedelta(hours=1)):
        assert _is_signed_in(browser)


def test_mfa_cannot_be_passed_on_a_session_past_its_pre_mfa_lifetime(
    app: FastAPI, user_id: UUID
) -> None:
    """The check in `rotate_after_mfa` itself, for a session resolved just before 15 minutes."""
    browser = _signed_in(app)
    token = browser.cookies["cf_session"]
    with system_session() as db:
        session_id = db.execute(
            select(sessions.StaffSession.id).where(
                sessions.StaffSession.token_hash == hash_token(token)
            )
        ).scalar_one()
    with freeze_time(datetime.now(UTC) + timedelta(minutes=15, seconds=1)), system_session() as db:
        assert sessions.rotate_after_mfa(db, session_id) is None
