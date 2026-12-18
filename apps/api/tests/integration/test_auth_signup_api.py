"""`POST /auth/signup` and `/auth/verify-email`: real database (app role, RLS) and Valkey."""

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Connection, func, select, text, update

from app.core.db import system_session, tenant_session
from app.core.errors import ValidationFailedError
from app.core.request_context import RequestMeta
from app.core.security import hash_token, verify_password
from app.integrations.email.base import EmailMessage
from app.integrations.email.fake import FakeEmailSender
from app.modules.audit.models import AuditEvent
from app.modules.auth import emails as auth_emails
from app.modules.auth.models import AuthToken, User
from app.modules.auth.schemas import SignupRequest
from app.modules.auth.service import sign_up, verify_email
from app.modules.firms.models import Firm, Membership
from app.modules.templates.models import ChecklistTemplate
from app.workers.celery_app import celery_app
from app.workers.tasks import emails as email_tasks
from tests.factories import make_firm, make_staff, make_user
from tests.support import with_csrf

SIGNUP = "/api/v1/auth/signup"
VERIFY = "/api/v1/auth/verify-email"
PASSWORD = "correct horse battery staple"  # noqa: S105  # test value
EMAIL = "sarah@example.com"
BODY = {
    "firm_name": "Smith & Co Accountants",
    "full_name": "Sarah Smith",
    "email": EMAIL,
    "password": PASSWORD,
    "country": "GB",
    "timezone": "Europe/London",
}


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


def _signup(api: TestClient, **overrides: Any) -> Response:
    return api.post(SIGNUP, json=BODY | overrides)


def _verify(api: TestClient, token: str, password: str = PASSWORD) -> Response:
    return api.post(VERIFY, json={"token": token, "password": password})


def _token(message: EmailMessage) -> str:
    found = re.search(r"/verify-email\?token=([A-Za-z0-9_-]{43})", message.text)
    assert found is not None
    return found.group(1)


def _user(email: str = EMAIL) -> User:
    with system_session() as db:
        return db.execute(select(User).where(User.email == email)).scalar_one()


def _count(model: type) -> int:
    with system_session() as db:
        return db.execute(select(func.count()).select_from(model)).scalar_one()


def _firm_of(user_id: UUID) -> UUID:
    with system_session() as db:
        query = text("SELECT firm_id FROM memberships_for_user(:user_id)")
        firm_id = db.execute(query, {"user_id": user_id}).scalar_one()
    assert isinstance(firm_id, UUID)
    return firm_id


def _audit_actions(firm_id: UUID) -> list[str]:
    with tenant_session(firm_id) as db:
        return list(db.execute(select(AuditEvent.action).order_by(AuditEvent.id)).scalars())


# --- signup -----------------------------------------------------------------------------------


def test_signup_creates_the_firm_and_its_unverified_owner(
    api: TestClient, outbox: list[EmailMessage]
) -> None:
    response = _signup(api)

    assert response.status_code == 202
    assert response.content == b""
    user = _user()
    assert user.full_name == "Sarah Smith"
    assert user.email_verified_at is None
    assert user.password_hash is not None
    assert PASSWORD not in user.password_hash
    assert verify_password(user.password_hash, PASSWORD)
    firm_id = _firm_of(user.id)
    with tenant_session(firm_id) as db:
        firm = db.execute(select(Firm)).scalar_one()
        membership = db.execute(select(Membership)).scalar_one()
    assert (firm.name, firm.country, firm.timezone) == (
        "Smith & Co Accountants",
        "GB",
        "Europe/London",
    )
    assert re.fullmatch(r"smith-co-accountants-[0-9a-f]{8}", firm.slug)
    assert firm.plan_code == "trial"
    assert firm.trial_ends_at is not None
    assert timedelta(days=13) < firm.trial_ends_at - datetime.now(UTC) <= timedelta(days=14)
    assert (membership.user_id, membership.role) == (user.id, "owner")
    assert _audit_actions(firm_id) == ["firm.created", "auth.signed_up"]


def test_signup_gives_the_new_firm_the_three_system_templates(
    api: TestClient, outbox: list[EmailMessage]
) -> None:
    _signup(api)

    with tenant_session(_firm_of(_user().id)) as db:
        names = set(db.execute(select(ChecklistTemplate.name)).scalars())
    assert names == {"UK MTD quarterly", "UK year-end", "General onboarding"}


def test_signup_emails_a_single_use_link_and_stores_only_its_hash(
    api: TestClient, outbox: list[EmailMessage]
) -> None:
    _signup(api)

    [message] = outbox
    assert message.to == EMAIL
    assert message.subject == "Confirm your email for ClientFlow"
    assert "Smith & Co" not in message.text  # anyone can sign up with someone else's address
    token = _token(message)
    with system_session() as db:
        row = db.execute(select(AuthToken)).scalar_one()
    assert row.token_hash == hash_token(token)
    assert (row.purpose, row.user_id, row.used_at) == ("verify_email", _user().id, None)
    assert timedelta(hours=23) < row.expires_at - datetime.now(UTC) <= timedelta(hours=24)


def test_signup_logs_neither_the_password_nor_the_token(
    api: TestClient,
    outbox: list[EmailMessage],
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    _signup(api)

    logs = capsys.readouterr().out + caplog.text
    assert PASSWORD not in logs
    assert _token(outbox[0]) not in logs
    assert EMAIL not in logs


def test_signup_still_succeeds_when_the_email_cannot_be_queued(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(email_tasks, "enqueue_auth_email", lambda *args: False)

    assert _signup(api).status_code == 202
    assert _user().email_verified_at is None


# --- no account enumeration -------------------------------------------------------------------


def _visible(response: Response) -> tuple[int, bytes, set[str]]:
    return response.status_code, response.content, set(response.headers)


def test_repeat_signup_for_an_unverified_account_sends_a_new_link_and_changes_nothing(
    api: TestClient, outbox: list[EmailMessage]
) -> None:
    first = _signup(api)
    before = _user()

    second = _signup(
        api,
        email="Sarah@Example.com",
        password="a different long password",  # noqa: S106
        full_name="Mallory",
        firm_name="Mallory Ltd",
    )

    assert _visible(second) == _visible(first)
    after = _user()
    assert (after.id, after.password_hash, after.full_name) == (
        before.id,
        before.password_hash,
        "Sarah Smith",
    )
    assert _count(User) == 1
    assert _count(AuthToken) == 2
    assert [message.subject for message in outbox] == ["Confirm your email for ClientFlow"] * 2
    assert _token(outbox[0]) != _token(outbox[1])
    assert outbox[1].to == EMAIL  # the stored address, not the one typed this time


def test_repeat_signup_for_a_verified_account_tells_the_owner_only(
    api: TestClient, outbox: list[EmailMessage]
) -> None:
    first = _signup(api)
    assert _verify(api, _token(outbox[0])).status_code == 204
    before = _user()
    outbox.clear()

    second = _signup(api, password="a different long password")  # noqa: S106

    assert _visible(second) == _visible(first)
    assert _user().password_hash == before.password_hash
    assert _count(AuthToken) == 1
    [message] = outbox
    assert message.to == EMAIL
    assert message.subject == "You already have a ClientFlow account"
    assert "http://localhost:3000/login" in message.text
    assert "token=" not in message.text + message.html


def test_demo_accounts_never_receive_email(api: TestClient, outbox: list[EmailMessage]) -> None:
    make_user(EMAIL, is_demo=True)

    assert _signup(api).status_code == 202
    assert outbox == []


def test_signup_with_a_members_address_creates_no_second_firm(
    api: TestClient, outbox: list[EmailMessage]
) -> None:
    firm_id = make_firm()
    make_staff(firm_id, email=EMAIL, email_verified_at=datetime.now(UTC))

    assert _signup(api).status_code == 202
    assert _count(User) == 1
    assert [message.subject for message in outbox] == ["You already have a ClientFlow account"]


# --- validation -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("password", "code"),
    [
        ("short", "too_short"),
        ("password1234", "too_common"),
        ("sarah@example.com", "matches_email"),
    ],
)
def test_weak_passwords_are_refused_without_being_echoed(
    api: TestClient, outbox: list[EmailMessage], password: str, code: str
) -> None:
    response = _signup(api, password=password)

    assert response.status_code == 422
    errors = response.json()["errors"]
    assert {"password"} == {error["field"] for error in errors}
    assert code in {error["code"] for error in errors}
    assert all(password not in error["message"] for error in errors)
    assert _count(User) == 0
    assert outbox == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("firm_name", "   "),
        ("firm_name", "x" * 121),
        ("firm_name", "Urgent: verify at http://evil.example"),
        ("full_name", "see www.evil.example"),
        ("full_name", "Sarah\u202eSmith"),
        ("email", "not-an-address"),
        ("email", "sarah@localhost"),
        ("email", "a@example.com, b@example.com"),
        ("email", "adm\u0130n@example.com"),  # citext matches "admin", the rate limit would not
        ("email", "sarah@example.com."),
        ("country", "gb"),
        ("country", "GBR"),
        ("timezone", "Mars/Olympus"),
        ("timezone", "../../etc/passwd"),
        ("password", "x" * 2000),
    ],
)
def test_invalid_fields_are_refused(
    api: TestClient, outbox: list[EmailMessage], field: str, value: str
) -> None:
    response = _signup(api, **{field: value})

    assert response.status_code == 422
    assert response.json()["code"] == "validation_failed"
    assert [error["field"] for error in response.json()["errors"]] == [field]
    assert _count(User) == 0


def test_unknown_fields_are_refused(api: TestClient) -> None:
    assert _signup(api, plan_code="firm").status_code == 422


def test_names_are_trimmed_to_one_line(api: TestClient, outbox: list[EmailMessage]) -> None:
    _signup(api, full_name="  Sarah \n  Smith  ")

    assert _user().full_name == "Sarah Smith"


# --- rate limits ------------------------------------------------------------------------------


def test_signup_is_limited_per_ip(api: TestClient, outbox: list[EmailMessage]) -> None:
    for _ in range(5):
        _signup(api, email="")  # invalid requests count too

    response = _signup(api)

    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
    assert _count(User) == 0


def test_signup_is_limited_per_email_so_an_inbox_cannot_be_flooded(
    api: TestClient, outbox: list[EmailMessage]
) -> None:
    for _ in range(3):
        assert _signup(api).status_code == 202

    response = _signup(api, email="SARAH@example.com")

    assert response.status_code == 429
    assert len(outbox) == 3


def test_rejected_passwords_do_not_use_up_the_email_limit(
    api: TestClient, outbox: list[EmailMessage]
) -> None:
    for _ in range(3):
        assert _signup(api, password="password1234").status_code == 422  # noqa: S106

    assert _signup(api).status_code == 202
    assert len(outbox) == 1


# --- verify email -----------------------------------------------------------------------------


@pytest.fixture
def token(api: TestClient, outbox: list[EmailMessage]) -> str:
    _signup(api)
    return _token(outbox[0])


def test_verify_email_marks_the_user_verified_once(api: TestClient, token: str) -> None:
    response = _verify(api, token)

    assert response.status_code == 204
    user = _user()
    assert user.email_verified_at is not None
    assert _audit_actions(_firm_of(user.id))[-1] == "auth.email_verified"

    again = _verify(api, token)

    assert again.status_code == 422
    assert again.json()["errors"] == [
        {
            "field": "token",
            "code": "invalid_or_expired",
            "message": "This link is invalid or has expired.",
        }
    ]


def test_verifying_consumes_every_other_verification_link(
    api: TestClient, outbox: list[EmailMessage], token: str
) -> None:
    _signup(api)
    newer = _token(outbox[1])

    assert _verify(api, newer).status_code == 204
    assert _verify(api, token).status_code == 422


def test_an_expired_link_does_not_verify(api: TestClient, token: str) -> None:
    with system_session() as db:
        db.execute(update(AuthToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))

    assert _verify(api, token).status_code == 422
    assert _user().email_verified_at is None


def test_a_token_for_another_purpose_does_not_verify(api: TestClient, token: str) -> None:
    with system_session() as db:
        db.execute(update(AuthToken).values(purpose="reset_password"))

    assert _verify(api, token).status_code == 422
    assert _user().email_verified_at is None


def test_the_wrong_password_neither_verifies_nor_spends_the_link(
    api: TestClient, token: str
) -> None:
    response = _verify(api, token, "not the password at all")

    assert response.status_code == 422
    assert response.json()["errors"] == [
        {
            "field": "password",
            "code": "incorrect",
            "message": "That is not the password for this account.",
        }
    ]
    assert "not the password" not in response.text.replace("That is not the password", "")
    assert _user().email_verified_at is None
    assert _verify(api, token).status_code == 204


def test_verifying_needs_the_password(api: TestClient, token: str) -> None:
    response = api.post(VERIFY, json={"token": token})

    assert response.status_code == 422
    assert [error["field"] for error in response.json()["errors"]] == ["password"]
    assert _user().email_verified_at is None


def test_an_account_someone_else_opened_cannot_be_activated_by_its_owner_clicking(
    api: TestClient, outbox: list[EmailMessage]
) -> None:
    """Pre-hijacking: the attacker signs up first with their own password."""
    _signup(api, password="the attacker's passphrase")  # noqa: S106
    _signup(api)  # the real owner signs up and receives a fresh link

    for message in outbox:
        assert _verify(api, _token(message)).status_code == 422

    assert _user().email_verified_at is None


def test_password_guesses_are_limited_per_account(api: TestClient, token: str) -> None:
    for attempt in range(10):
        assert _verify(api, token, f"wrong password number {attempt}").status_code == 422

    assert _verify(api, token).status_code == 429
    assert _user().email_verified_at is None


def test_two_links_used_at_the_same_moment_do_not_deadlock(
    migrated_app: object, valkey_client: redis.Redis, outbox: list[EmailMessage]
) -> None:
    """Real commits and two connections: both clicks must end cleanly, exactly one winning."""
    for attempt in range(25):
        email = f"race-{uuid4().hex}@example.com"
        data = SignupRequest.model_validate(BODY | {"email": email})
        outbox.clear()
        sign_up(data, RequestMeta())
        sign_up(data, RequestMeta())  # a second live link
        tokens = [_token(message) for message in outbox]
        start = threading.Barrier(2)

        def click(token: str, start: threading.Barrier = start) -> str:
            start.wait()
            try:
                verify_email(token, PASSWORD, RequestMeta())
            except ValidationFailedError:
                return "refused"
            return "verified"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = sorted(pool.map(click, tokens))

        assert results == ["refused", "verified"], attempt


@pytest.mark.parametrize("bad", ["", "a" * 42, "a" * 44, "!" * 43, "a" * 43])
def test_unknown_and_malformed_tokens_are_refused(api: TestClient, bad: str) -> None:
    response = _verify(api, bad)

    assert response.status_code == 422
    assert bad == "" or bad not in response.text


def test_verify_email_is_rate_limited(api: TestClient) -> None:
    for _ in range(20):
        _verify(api, "a" * 43)

    assert _verify(api, "a" * 43).status_code == 429
