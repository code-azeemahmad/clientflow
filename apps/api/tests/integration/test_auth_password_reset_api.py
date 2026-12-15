"""`POST /auth/password/forgot` and `/auth/password/reset`: real database (app role, RLS) and
Valkey, email tasks run in-process."""

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from functools import cache
from uuid import UUID, uuid4

import pytest
import redis
from fastapi.testclient import TestClient
from freezegun import freeze_time
from httpx import Response
from sqlalchemy import Connection, Engine, delete, func, select, update

from app.core.db import system_session, tenant_session
from app.core.errors import ValidationFailedError
from app.core.request_context import RequestMeta
from app.core.security import (
    encrypt_field,
    hash_password,
    hash_token,
    new_field_encryption_key,
    new_totp_secret,
)
from app.integrations.email.base import EmailMessage
from app.integrations.email.fake import FakeEmailSender
from app.modules.audit.models import AuditEvent
from app.modules.auth import emails as auth_emails
from app.modules.auth import lockout
from app.modules.auth.models import AuthToken, StaffSession, User
from app.modules.auth.password_reset import request_reset, reset_password
from app.modules.auth.schemas import SignupRequest
from app.modules.auth.service import sign_up
from app.modules.firms.models import Firm, Membership
from app.workers.celery_app import celery_app
from tests.factories import make_firm, make_staff, make_staff_session, make_user
from tests.support import with_csrf

FORGOT = "/api/v1/auth/password/forgot"
RESET = "/api/v1/auth/password/reset"
LOGIN = "/api/v1/auth/login"
OLD_PASSWORD = "correct horse battery staple"  # noqa: S105  # test value
NEW_PASSWORD = "a much better passphrase now"  # noqa: S105  # test value
EMAIL = "sarah@example.com"
INVALID_LINK = (422, "token", "invalid_or_expired")
SIGNUP = {
    "firm_name": "Race & Co",
    "full_name": "Sam Race",
    "email": EMAIL,
    "password": OLD_PASSWORD,
    "country": "GB",
    "timezone": "Europe/London",
}


@cache
def _old_hash() -> str:
    return hash_password(OLD_PASSWORD)


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> list[EmailMessage]:
    """Runs email tasks in-process and collects what would have been sent."""
    sender = FakeEmailSender()
    monkeypatch.setattr(auth_emails, "get_email_sender", lambda: sender)
    monkeypatch.setitem(celery_app.conf, "task_always_eager", True)
    monkeypatch.setitem(celery_app.conf, "task_eager_propagates", True)
    return sender.sent


@pytest.fixture
def api(client: TestClient, db: Connection, valkey_client: redis.Redis) -> TestClient:
    return with_csrf(client)


@pytest.fixture
def firm_id(db: Connection) -> UUID:
    return make_firm()


@pytest.fixture
def user_id(firm_id: UUID) -> UUID:
    return make_staff(
        firm_id, email=EMAIL, password_hash=_old_hash(), email_verified_at=datetime.now(UTC)
    )


def _forgot(api: TestClient, email: str = EMAIL) -> Response:
    return api.post(FORGOT, json={"email": email})


def _reset(api: TestClient, token: str, password: str = NEW_PASSWORD) -> Response:
    return api.post(RESET, json={"token": token, "new_password": password})


def _token_in(message: EmailMessage) -> str:
    found = re.search(r"/reset\?token=([A-Za-z0-9_-]{43})", message.text)
    assert found is not None
    return found.group(1)


def _link_token(api: TestClient, outbox: list[EmailMessage]) -> str:
    assert _forgot(api).status_code == 202
    return _token_in(outbox[-1])


def _user() -> User:
    with system_session() as db:
        return db.execute(select(User).where(User.email == EMAIL)).scalar_one()


def _tokens() -> list[AuthToken]:
    with system_session() as db:
        return list(db.execute(select(AuthToken).order_by(AuthToken.created_at)).scalars())


def _actions(firm_id: UUID) -> list[str]:
    with tenant_session(firm_id) as db:
        return list(db.execute(select(AuditEvent.action).order_by(AuditEvent.id)).scalars())


def _field_error(response: Response) -> tuple[int, str, str]:
    error = response.json()["errors"][0]
    return response.status_code, error["field"], error["code"]


def _logs_in(api: TestClient, password: str) -> bool:
    return api.post(LOGIN, json={"email": EMAIL, "password": password}).status_code == 200


# --- forgot --------------------------------------------------------------------------------------


def test_forgot_emails_a_single_use_link_and_stores_only_its_hash(
    api: TestClient, firm_id: UUID, user_id: UUID, outbox: list[EmailMessage]
) -> None:
    token = _link_token(api, outbox)

    [message] = outbox
    assert message.to == EMAIL
    assert message.subject == "Reset your ClientFlow password"
    [stored] = _tokens()
    assert (stored.purpose, stored.user_id, stored.firm_id) == ("reset_password", user_id, firm_id)
    assert stored.token_hash == hash_token(token)
    assert timedelta(minutes=29) < stored.expires_at - datetime.now(UTC) <= timedelta(minutes=30)
    assert _actions(firm_id) == ["auth.password_reset_requested"]


@pytest.mark.parametrize("known", [True, False])
def test_forgot_answers_the_same_for_any_address(
    api: TestClient, firm_id: UUID, outbox: list[EmailMessage], known: bool
) -> None:
    if known:
        make_staff(firm_id, email=EMAIL, password_hash=_old_hash())

    response = _forgot(api)

    assert (response.status_code, response.content) == (202, b"")
    assert len(outbox) == int(known)


def test_demo_accounts_get_no_reset_link(
    api: TestClient, firm_id: UUID, outbox: list[EmailMessage]
) -> None:
    make_staff(firm_id, email=EMAIL, is_demo=True)

    assert _forgot(api).status_code == 202
    assert outbox == []
    assert _tokens() == []


def test_forgot_is_limited_per_address_registered_or_not(
    api: TestClient, outbox: list[EmailMessage]
) -> None:
    statuses = [_forgot(api, "nobody@example.com").status_code for _ in range(4)]

    assert statuses == [202, 202, 202, 429]


def test_forgot_is_limited_per_ip(api: TestClient, outbox: list[EmailMessage]) -> None:
    statuses = [_forgot(api, f"person{n}@example.com").status_code for n in range(6)]

    assert statuses == [202] * 5 + [429]


def test_a_user_in_no_firm_gets_no_link(api: TestClient, outbox: list[EmailMessage]) -> None:
    make_user(EMAIL, password_hash=_old_hash())

    assert _forgot(api).status_code == 202
    assert outbox == []
    assert _tokens() == []


def test_forgot_rejects_a_malformed_body(api: TestClient) -> None:
    assert api.post(FORGOT, json={"email": "not an address"}).status_code == 422
    assert api.post(FORGOT, json={"email": EMAIL, "extra": 1}).status_code == 422


# --- reset ---------------------------------------------------------------------------------------


def test_reset_sets_the_new_password(
    api: TestClient, firm_id: UUID, user_id: UUID, outbox: list[EmailMessage]
) -> None:
    token = _link_token(api, outbox)

    response = _reset(api, token)

    assert (response.status_code, response.content) == (204, b"")
    assert _logs_in(api, NEW_PASSWORD)
    assert not _logs_in(api, OLD_PASSWORD)
    assert "auth.password_reset" in _actions(firm_id)


def test_reset_does_not_sign_the_user_in(
    api: TestClient, user_id: UUID, outbox: list[EmailMessage]
) -> None:
    token = _link_token(api, outbox)

    response = _reset(api, token)

    assert response.status_code == 204
    assert "cf_session" not in response.headers.get("set-cookie", "")


def test_an_older_link_still_works_until_one_is_used(
    api: TestClient, user_id: UUID, outbox: list[EmailMessage]
) -> None:
    first = _link_token(api, outbox)
    _link_token(api, outbox)

    assert _reset(api, first).status_code == 204


def test_reset_ends_every_session_and_every_outstanding_link(
    api: TestClient, firm_id: UUID, user_id: UUID, outbox: list[EmailMessage]
) -> None:
    other_firm = make_firm()
    sessions = [make_staff_session(firm_id, user_id), make_staff_session(other_firm, user_id)]
    first, second = _link_token(api, outbox), _link_token(api, outbox)

    assert _reset(api, second).status_code == 204

    with system_session() as db:
        revoked = db.execute(
            select(func.count())
            .select_from(StaffSession)
            .where(StaffSession.token_hash.in_(sessions), StaffSession.revoked_at.is_not(None))
        ).scalar_one()
    assert revoked == 2
    assert all(token.used_at is not None for token in _tokens())
    assert _field_error(_reset(api, first)) == INVALID_LINK


def test_a_link_works_once(api: TestClient, user_id: UUID, outbox: list[EmailMessage]) -> None:
    token = _link_token(api, outbox)
    assert _reset(api, token).status_code == 204

    assert _field_error(_reset(api, token, "yet another good passphrase")) == INVALID_LINK


def test_a_link_expires_after_30_minutes(
    api: TestClient, user_id: UUID, outbox: list[EmailMessage]
) -> None:
    token = _link_token(api, outbox)

    with freeze_time(datetime.now(UTC) + timedelta(minutes=31)):
        assert _field_error(_reset(api, token)) == INVALID_LINK
    assert _logs_in(api, OLD_PASSWORD)


def test_unknown_and_verification_tokens_are_refused(
    api: TestClient, firm_id: UUID, user_id: UUID
) -> None:
    raw = "a" * 43
    with system_session() as db:
        db.add(
            AuthToken(
                purpose="verify_email",
                user_id=user_id,
                firm_id=firm_id,
                token_hash=hash_token(raw),
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )

    assert _field_error(_reset(api, raw)) == INVALID_LINK
    assert _field_error(_reset(api, "b" * 43)) == INVALID_LINK


def test_a_weak_password_is_refused_and_the_link_stays_usable(
    api: TestClient, user_id: UUID, outbox: list[EmailMessage]
) -> None:
    token = _link_token(api, outbox)

    response = _reset(api, token, "short")

    assert _field_error(response) == (422, "new_password", "too_short")
    assert _reset(api, token).status_code == 204


def test_a_password_resembling_the_email_is_refused(
    api: TestClient, user_id: UUID, outbox: list[EmailMessage]
) -> None:
    token = _link_token(api, outbox)

    response = _reset(api, token, "sarah@example.com is mine")

    assert _field_error(response) == (422, "new_password", "matches_email")


def test_a_demo_users_link_is_refused(api: TestClient, firm_id: UUID) -> None:
    demo = make_staff(firm_id, email=EMAIL, is_demo=True)
    raw = "d" * 43
    with system_session() as db:
        db.add(
            AuthToken(
                purpose="reset_password",
                user_id=demo,
                firm_id=firm_id,
                token_hash=hash_token(raw),
                expires_at=datetime.now(UTC) + timedelta(minutes=30),
            )
        )

    assert _field_error(_reset(api, raw)) == INVALID_LINK


def test_reset_is_limited_per_ip(api: TestClient) -> None:
    statuses = [_reset(api, "e" * 43).status_code for _ in range(21)]

    assert statuses == [422] * 20 + [429]


def test_reset_rejects_a_malformed_body(api: TestClient) -> None:
    for body in ({}, {"token": "x", "new_password": NEW_PASSWORD}, {"token": "a" * 43}):
        assert api.post(RESET, json=body).status_code == 422


def test_reset_lifts_the_lock_and_forgets_counted_failures(
    api: TestClient, user_id: UUID, valkey_client: redis.Redis, outbox: list[EmailMessage]
) -> None:
    for _ in range(9):  # one short of the lock
        api.post(LOGIN, json={"email": EMAIL, "password": "not the password at all"})
    with system_session() as db:
        locked = datetime.now(UTC) + lockout.MFA_DAILY_LOCK_DURATION
        db.execute(update(User).values(locked_until=locked))
    token = _link_token(api, outbox)

    assert _reset(api, token).status_code == 204

    assert _user().locked_until is None
    assert list(valkey_client.scan_iter("rl:auth.login_failure:*")) == []
    # A typo after the reset is one failure, not the one that locks.
    api.post(LOGIN, json={"email": EMAIL, "password": "not the password at all"})
    assert _user().locked_until is None


def test_only_the_first_reset_in_a_day_lifts_the_lock(
    api: TestClient, firm_id: UUID, user_id: UUID, outbox: list[EmailMessage]
) -> None:
    """Otherwise whoever holds the mailbox could reset after every few wrong codes."""
    with system_session() as db:
        db.execute(update(User).values(failed_login_count=1))
    assert _reset(api, _link_token(api, outbox)).status_code == 204
    with system_session() as db:
        locked = datetime.now(UTC) + lockout.MFA_DAILY_LOCK_DURATION
        db.execute(update(User).values(locked_until=locked))

    assert _reset(api, _link_token(api, outbox), "a second new passphrase").status_code == 204

    assert _user().locked_until == locked
    assert _logs_in(api, "a second new passphrase") is False  # locked, though the password changed
    with tenant_session(firm_id) as db:
        lifted = db.execute(
            select(AuditEvent.metadata_["lock_lifted"].as_boolean())
            .where(AuditEvent.action == "auth.password_reset")
            .order_by(AuditEvent.id)
        ).scalars()
        assert list(lifted) == [True, False]


def test_a_reset_with_nothing_to_lift_keeps_the_days_allowance(
    api: TestClient, user_id: UUID, outbox: list[EmailMessage]
) -> None:
    assert _reset(api, _link_token(api, outbox)).status_code == 204  # nothing locked
    with system_session() as db:
        locked = datetime.now(UTC) + lockout.LOCK_DURATION
        db.execute(update(User).values(locked_until=locked, failed_login_count=10))

    assert _reset(api, _link_token(api, outbox), "a second new passphrase").status_code == 204

    assert _user().locked_until is None


def test_a_link_stops_working_when_the_user_leaves_every_firm(
    api: TestClient, firm_id: UUID, user_id: UUID, outbox: list[EmailMessage]
) -> None:
    token = _link_token(api, outbox)
    with tenant_session(firm_id) as db:
        db.execute(delete(Membership).where(Membership.user_id == user_id))

    assert _field_error(_reset(api, token)) == INVALID_LINK


def test_reset_verifies_the_email_and_keeps_mfa(
    api: TestClient, firm_id: UUID, outbox: list[EmailMessage], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FIELD_ENCRYPTION_KEY", new_field_encryption_key())
    secret = encrypt_field(new_totp_secret())
    enrolled = datetime.now(UTC) - timedelta(days=1)
    make_staff(
        firm_id,
        email=EMAIL,
        password_hash=_old_hash(),
        mfa_secret_enc=secret,
        mfa_enabled_at=enrolled,
    )
    token = _link_token(api, outbox)

    assert _reset(api, token).status_code == 204

    user = _user()
    assert user.email_verified_at is not None
    assert (user.mfa_secret_enc, user.mfa_enabled_at) == (secret, enrolled)


def test_two_links_used_at_the_same_moment_reset_once(
    migrated_app: object,
    superuser_db: Engine,
    valkey_client: redis.Redis,
    outbox: list[EmailMessage],
) -> None:
    """Real commits and two connections: both requests end cleanly, exactly one winning."""
    emails = [f"race-{uuid4().hex}@example.com" for _ in range(10)]
    try:
        for attempt, email in enumerate(emails):  # 10: each costs a sign-up and two hashes
            assert _race(email, outbox) == ["refused", "reset"], attempt
    finally:  # committed rows: later tests may count tokens or users
        with superuser_db.begin() as connection:
            users = select(User.id).where(User.email.in_(emails))
            firms = select(Membership.firm_id).where(Membership.user_id.in_(users))
            connection.execute(delete(Firm).where(Firm.id.in_(firms)))
            connection.execute(delete(User).where(User.email.in_(emails)))


def _race(email: str, outbox: list[EmailMessage]) -> list[str]:
    sign_up(SignupRequest.model_validate(SIGNUP | {"email": email}), RequestMeta())
    outbox.clear()
    request_reset(email, RequestMeta())
    request_reset(email, RequestMeta())
    tokens = [_token_in(message) for message in outbox]
    start = threading.Barrier(2)

    def use(token: str) -> str:
        start.wait()
        try:
            reset_password(token, NEW_PASSWORD, RequestMeta())
        except ValidationFailedError:
            return "refused"
        return "reset"

    with ThreadPoolExecutor(max_workers=2) as pool:
        return sorted(pool.map(use, tokens))
