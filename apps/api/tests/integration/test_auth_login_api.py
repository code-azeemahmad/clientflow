"""CSRF, login, lockout, sessions, logout and `/auth/me`: real database (app role, RLS) and
Valkey."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Annotated, Any
from uuid import UUID

import pytest
import redis
from argon2 import PasswordHasher
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from freezegun import freeze_time
from httpx import Response
from sqlalchemy import Connection, delete, select, update

from app.core.db import system_session, tenant_session
from app.core.deps import require_owner
from app.core.ratelimit import parse_rate
from app.core.security import hash_password, hash_token, password_needs_rehash, verify_password
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.auth import login as login_service
from app.modules.auth.models import StaffSession, User
from app.modules.auth.sessions import StaffContext
from app.modules.firms.models import Membership
from tests.factories import make_firm, make_membership, make_staff, make_user
from tests.support import csrf_browser

BASE = "https://testserver"  # the cookies are `Secure`
CSRF = "/api/v1/auth/csrf"
LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/auth/me"
PASSWORD = "correct horse battery staple"  # noqa: S105  # test value
EMAIL = "sarah@example.com"
OWNER_ONLY = "/api/v1/_test/owner-only"


@cache
def _password_hash() -> str:
    return hash_password(PASSWORD)


def _owner_only(staff: Annotated[StaffContext, Depends(require_owner)]) -> dict[str, str]:
    return {"role": staff.role}


def _app() -> FastAPI:
    app = create_app()
    app.add_api_route(OWNER_ONLY, _owner_only, methods=["GET"])
    return app


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    return _app()


@pytest.fixture
def api(app: FastAPI) -> Iterator[TestClient]:
    with csrf_browser(app) as browser:
        yield browser


@pytest.fixture
def firm_id(db: Connection) -> UUID:
    return make_firm(name="Smith & Co")


def _staff(firm_id: UUID, role: str = "owner", **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "email": EMAIL,
        "full_name": "Sarah Smith",
        "password_hash": _password_hash(),
        "email_verified_at": datetime.now(UTC),
    }
    return make_staff(firm_id, role, **(values | overrides))


@pytest.fixture
def user_id(firm_id: UUID) -> UUID:
    return _staff(firm_id)


def _login(api: TestClient, password: str = PASSWORD, email: str = EMAIL) -> Response:
    response = api.post(LOGIN, json={"email": email, "password": password})
    if response.status_code == 200:  # the CSRF cookie is rotated on login
        api.headers["X-CSRF-Token"] = api.cookies["cf_csrf"]
    return response


def _signed_in(api: TestClient) -> str:
    """Log in and pass MFA (T2.5 adds the real step); returns the raw session token."""
    assert _login(api).status_code == 200
    token: str = api.cookies["cf_session"]
    with system_session() as db:
        db.execute(
            update(StaffSession)
            .where(StaffSession.token_hash == hash_token(token))
            .values(mfa_verified=True)
        )
    return token


def _user(user_id: UUID) -> User:
    with system_session() as db:
        return db.execute(select(User).where(User.id == user_id)).scalar_one()


def _sessions() -> list[StaffSession]:
    with system_session() as db:
        return list(db.execute(select(StaffSession)).scalars())


def _actions(firm_id: UUID) -> list[str]:
    with tenant_session(firm_id) as db:
        return list(db.execute(select(AuditEvent.action).order_by(AuditEvent.id)).scalars())


def _cookie_header(response: Response, name: str) -> str:
    headers = response.headers.get_list("set-cookie")
    return next(header for header in headers if header.startswith(f"{name}=")).lower()


def _problem(response: Response) -> tuple[int, str, str]:
    body = response.json()
    return response.status_code, body["code"], body["detail"]


BAD_CREDENTIALS = (401, "unauthenticated", "Incorrect email or password.")


# --- CSRF ----------------------------------------------------------------------------------------


def test_csrf_cookie_is_readable_by_the_web_app_and_protected(app: FastAPI) -> None:
    response = TestClient(app, base_url=BASE).get(CSRF)

    assert response.status_code == 204
    cookie = _cookie_header(response, "cf_csrf")
    for attribute in ("secure", "samesite=lax", "path=/"):
        assert attribute in cookie
    assert "httponly" not in cookie


# --- login ---------------------------------------------------------------------------------------


def test_login_opens_a_session_that_still_needs_mfa(
    api: TestClient, firm_id: UUID, user_id: UUID
) -> None:
    csrf_before = api.cookies["cf_csrf"]

    response = _login(api)

    assert response.status_code == 200
    assert response.json() == {"mfa_enrolled": False}
    cookie = _cookie_header(response, "cf_session")
    for attribute in ("httponly", "secure", "samesite=lax", "path=/", "max-age=604800"):
        assert attribute in cookie
    assert api.cookies["cf_csrf"] != csrf_before

    [session] = _sessions()
    assert session.token_hash == hash_token(api.cookies["cf_session"])
    assert (session.user_id, session.firm_id, session.mfa_verified) == (user_id, firm_id, False)
    assert session.expires_at - session.created_at <= timedelta(days=7, seconds=5)
    assert _user(user_id).last_login_at is not None
    assert _actions(firm_id) == ["auth.login_succeeded"]


def test_login_says_when_mfa_is_already_enrolled(api: TestClient, firm_id: UUID) -> None:
    _staff(firm_id, mfa_enabled_at=datetime.now(UTC))

    assert _login(api).json() == {"mfa_enrolled": True}


def test_login_ignores_the_case_of_the_address(api: TestClient, user_id: UUID) -> None:
    assert _login(api, email=EMAIL.upper()).status_code == 200


@pytest.mark.parametrize(
    "account",
    ["wrong password", "unknown email", "unverified", "no firm", "demo user", "locked"],
)
def test_every_refused_login_looks_the_same(api: TestClient, firm_id: UUID, account: str) -> None:
    email, password = EMAIL, PASSWORD
    if account == "wrong password":
        _staff(firm_id)
        password = "not the password at all"  # noqa: S105
    elif account == "unknown email":
        email = "nobody@example.com"
    elif account == "unverified":
        _staff(firm_id, email_verified_at=None)
    elif account == "no firm":
        make_user(EMAIL, password_hash=_password_hash(), email_verified_at=datetime.now(UTC))
    elif account == "demo user":
        _staff(firm_id, password_hash=None, is_demo=True)
    else:
        _staff(firm_id, locked_until=datetime.now(UTC) + timedelta(minutes=5))

    response = _login(api, password, email)

    assert _problem(response) == BAD_CREDENTIALS
    assert "cf_session" not in api.cookies
    assert _sessions() == []


def test_a_failed_login_is_audited_with_its_reason(
    api: TestClient, firm_id: UUID, user_id: UUID
) -> None:
    _login(api, "not the password at all")

    with tenant_session(firm_id) as db:
        event = db.execute(select(AuditEvent)).scalar_one()
    assert (event.action, event.metadata_) == ("auth.login_failed", {"reason": "bad_password"})
    assert _user(user_id).failed_login_count == 1


def test_login_is_limited_per_address_and_ip(api: TestClient, user_id: UUID) -> None:
    for _ in range(10):
        _login(api, "not the password at all")

    assert _login(api).status_code == 429


def test_login_is_limited_per_ip(api: TestClient) -> None:
    for number in range(50):
        assert _login(api, email=f"user{number}@example.com").status_code == 401

    assert _login(api, email="user50@example.com").status_code == 429


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"email": EMAIL, "password": PASSWORD, "remember": True}, "remember"),
        ({"email": "not-an-address", "password": PASSWORD}, "email"),
        ({"email": EMAIL}, "password"),
        ({"email": EMAIL, "password": "x7-secret-" * 30}, "password"),
    ],
)
def test_login_rejects_a_malformed_body(api: TestClient, body: dict[str, Any], field: str) -> None:
    response = api.post(LOGIN, json=body)

    assert response.status_code == 422
    assert [error["field"] for error in response.json()["errors"]] == [field]
    assert PASSWORD not in response.text
    assert "x7-secret-" not in response.text


def test_login_upgrades_an_outdated_password_hash(api: TestClient, firm_id: UUID) -> None:
    old_hash = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)
    user_id = _staff(firm_id, password_hash=old_hash)

    assert _login(api).status_code == 200

    new_hash = _user(user_id).password_hash
    assert new_hash != old_hash
    assert verify_password(new_hash, PASSWORD)
    assert not password_needs_rehash(new_hash or "")


def _old_hash() -> str:
    return PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)


@pytest.mark.parametrize("state", ["unverified", "locked"])
def test_a_refused_login_does_no_extra_hashing(
    api: TestClient, firm_id: UUID, state: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Upgrading the hash only for a correct password would make a right guess slower."""
    refused: dict[str, Any] = (
        {"email_verified_at": None}
        if state == "unverified"
        else {"locked_until": datetime.now(UTC) + timedelta(minutes=5)}
    )
    _staff(firm_id, password_hash=_old_hash(), **refused)
    hashed: list[str] = []
    monkeypatch.setattr(login_service, "hash_password", hashed.append)

    assert _problem(_login(api)) == BAD_CREDENTIALS
    assert hashed == []


def test_a_hash_upgraded_by_a_parallel_login_still_lets_this_one_in(
    api: TestClient, firm_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id = _staff(firm_id, password_hash=_old_hash())
    real_verify = login_service.verify_password

    def verify_then_lose_the_race(password_hash: str | None, password: str) -> bool:
        matched = real_verify(password_hash, password)
        monkeypatch.setattr(login_service, "verify_password", real_verify)
        with system_session() as db:  # the other request stores the upgraded hash
            db.execute(
                update(User).where(User.id == user_id).values(password_hash=_password_hash())
            )
        return matched

    monkeypatch.setattr(login_service, "verify_password", verify_then_lose_the_race)

    assert _login(api).status_code == 200
    assert _user(user_id).password_hash == _password_hash()


def test_logging_in_again_ends_the_previous_session(api: TestClient, user_id: UUID) -> None:
    old = _signed_in(api)

    _signed_in(api)

    assert api.get(ME).status_code == 200
    assert sorted(session.revoked_at is not None for session in _sessions()) == [False, True]
    api.cookies.clear()  # otherwise both the old and the new cookie would be sent
    api.cookies.set("cf_session", old)
    assert api.get(ME).status_code == 401


def test_a_refused_login_leaves_the_current_session_alone(api: TestClient, user_id: UUID) -> None:
    _signed_in(api)

    _login(api, "not the password at all")

    assert api.get(ME).status_code == 200


def test_the_session_token_is_left_out_of_reprs() -> None:
    assert "raw-token" not in repr(login_service.LoggedIn("raw-token", mfa_enrolled=False))


# --- lockout -------------------------------------------------------------------------------------


def _fail(api: TestClient, times: int) -> None:
    for _ in range(times):
        assert _login(api, "not the password at all").status_code == 401


def test_ten_failures_lock_the_account_for_fifteen_minutes(
    app: FastAPI, api: TestClient, firm_id: UUID, user_id: UUID
) -> None:
    _fail(api, 10)

    locked_until = _user(user_id).locked_until
    assert locked_until is not None
    assert timedelta(minutes=14) < locked_until - datetime.now(UTC) <= timedelta(minutes=15)
    assert _actions(firm_id).count("auth.account_locked") == 1

    # From another address, so the per-IP limit is not what refuses it.
    elsewhere = csrf_browser(app, ip="198.51.100.7")
    assert _problem(_login(elsewhere)) == BAD_CREDENTIALS
    # Attempts while locked do not push the lock further out.
    _login(elsewhere, "not the password at all")
    assert _user(user_id).locked_until == locked_until

    # Nor do they grow the audit log, which nobody can prune.
    assert _actions(firm_id).count("auth.login_failed") == 10

    with freeze_time(datetime.now(UTC) + timedelta(minutes=16)):
        assert _login(elsewhere).status_code == 200
    assert _user(user_id).failed_login_count == 0
    assert _user(user_id).locked_until is None


def test_nine_failures_do_not_lock(api: TestClient, user_id: UUID) -> None:
    _fail(api, 9)

    assert _login(api).status_code == 200
    assert _user(user_id).failed_login_count == 0


# --- sessions and /auth/me -----------------------------------------------------------------------


def test_me_describes_the_signed_in_user_and_firm(
    api: TestClient, firm_id: UUID, user_id: UUID
) -> None:
    _staff(firm_id, "staff", email="colleague@example.com")
    _signed_in(api)

    response = api.get(ME)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["user"] == {"id": str(user_id), "email": EMAIL, "full_name": "Sarah Smith"}
    assert body["firm"]["id"] == str(firm_id)
    assert body["firm"]["name"] == "Smith & Co"
    assert (body["role"], body["plan"], body["is_demo"]) == ("owner", "trial", False)
    assert body["usage"] == {"active_clients": 0, "staff_users": 2, "storage_bytes": 0}


def test_me_needs_mfa(api: TestClient, user_id: UUID) -> None:
    _login(api)

    response = api.get(ME)

    assert (response.status_code, response.json()["code"]) == (401, "mfa_required")


@pytest.mark.parametrize("cookie", [None, "a" * 43, "not-a-token"])
def test_me_needs_a_session(api: TestClient, cookie: str | None) -> None:
    if cookie is not None:
        api.cookies.set("cf_session", cookie)

    response = api.get(ME)

    assert (response.status_code, response.json()["code"]) == (401, "unauthenticated")


def test_a_session_ends_after_twelve_idle_hours(api: TestClient, user_id: UUID) -> None:
    _signed_in(api)
    start = datetime.now(UTC)

    with freeze_time(start + timedelta(hours=11, minutes=59)):
        assert api.get(ME).status_code == 200  # and counts as activity
    with freeze_time(start + timedelta(hours=23, minutes=58)):
        assert api.get(ME).status_code == 200
    with freeze_time(start + timedelta(hours=36)):
        assert api.get(ME).status_code == 401


def test_a_session_ends_after_seven_days_however_busy(api: TestClient, user_id: UUID) -> None:
    _signed_in(api)
    start = datetime.now(UTC)

    for hours in range(11, 168, 11):
        with freeze_time(start + timedelta(hours=hours)):
            assert api.get(ME).status_code == 200
    with freeze_time(start + timedelta(days=7, minutes=1)):
        assert api.get(ME).status_code == 401


def test_last_seen_is_written_at_most_once_a_minute(api: TestClient, user_id: UUID) -> None:
    _signed_in(api)
    [before] = _sessions()

    with freeze_time(before.last_seen_at + timedelta(seconds=30)):
        api.get(ME)
    assert _sessions()[0].last_seen_at == before.last_seen_at

    with freeze_time(before.last_seen_at + timedelta(seconds=61)):
        api.get(ME)
    assert _sessions()[0].last_seen_at == before.last_seen_at + timedelta(seconds=61)


def test_losing_membership_ends_the_session(api: TestClient, firm_id: UUID, user_id: UUID) -> None:
    _signed_in(api)
    with tenant_session(firm_id) as db:
        db.execute(delete(Membership).where(Membership.user_id == user_id))

    assert api.get(ME).status_code == 401


def test_the_session_uses_the_oldest_firm(api: TestClient, firm_id: UUID, user_id: UUID) -> None:
    later = datetime.now(UTC) + timedelta(days=1)
    make_membership(make_firm(), user_id, "staff", created_at=later)
    _signed_in(api)

    assert api.get(ME).json()["firm"]["id"] == str(firm_id)


def test_the_api_limit_is_per_session(
    api: TestClient, user_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.core.deps.SESSION_RATE", parse_rate("2/m"))
    _signed_in(api)

    assert [api.get(ME).status_code for _ in range(3)] == [200, 200, 429]


# --- logout --------------------------------------------------------------------------------------


@pytest.mark.parametrize("passed_mfa", [True, False])
def test_logout_revokes_the_session(
    api: TestClient, firm_id: UUID, user_id: UUID, passed_mfa: bool
) -> None:
    if passed_mfa:
        token = _signed_in(api)
    else:
        _login(api)
        token = api.cookies["cf_session"]

    response = api.post(LOGOUT)

    assert response.status_code == 204
    assert "max-age=0" in _cookie_header(response, "cf_session")
    assert _sessions()[0].revoked_at is not None
    assert _actions(firm_id)[-1] == "auth.logged_out"
    api.cookies.set("cf_session", token)  # a stolen copy is worthless too
    assert (api.get(ME).status_code, api.get(ME).json()["code"]) == (401, "unauthenticated")


def test_logout_needs_a_session(api: TestClient) -> None:
    assert api.post(LOGOUT).status_code == 401


# --- owner role ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("role", "status"), [("owner", 200), ("staff", 403)])
def test_require_owner(api: TestClient, firm_id: UUID, role: str, status: int) -> None:
    _staff(firm_id, role)
    _signed_in(api)

    assert api.get(OWNER_ONLY).status_code == status


def test_the_hash_upgrade_never_overwrites_a_password_changed_meanwhile(
    api: TestClient, firm_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    old_hash = _old_hash()
    user_id = _staff(firm_id, password_hash=old_hash)
    replaced = hash_password("a brand new reset password")
    real_hash_password = login_service.hash_password

    def reset_meanwhile(password: str) -> str:
        # A password reset commits while the upgrade is hashing, outside the login transaction.
        with tenant_session(firm_id) as db:
            db.execute(update(User).where(User.id == user_id).values(password_hash=replaced))
        return real_hash_password(password)

    monkeypatch.setattr(login_service, "hash_password", reset_meanwhile)

    assert _login(api).status_code == 200
    assert _user(user_id).password_hash == replaced


def test_a_failed_hash_upgrade_does_not_fail_the_login(
    api: TestClient, firm_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    old_hash = _old_hash()
    user_id = _staff(firm_id, password_hash=old_hash)

    def broken(_: str) -> str:
        raise RuntimeError

    monkeypatch.setattr(login_service, "hash_password", broken)

    response = _login(api)

    assert response.status_code == 200
    assert "cf_session" in api.cookies  # signed in, with a cookie for the session it opened
    assert _user(user_id).password_hash == old_hash  # upgraded at a later login instead
