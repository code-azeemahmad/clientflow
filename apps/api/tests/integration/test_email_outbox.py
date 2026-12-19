"""The email outbox (docs/database.md §3.3, D-42): delivery, retries, superseded links, demo
firms, the daily caps, `send_now` and the stale sweep. Real database (app role, RLS)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, select, update

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.ratelimit import parse_rate
from app.core.security import hash_token
from app.integrations.email.base import EmailError, EmailMessage, EmailRejectedError
from app.integrations.email.fake import FakeEmailSender
from app.main import create_app
from app.modules.outbox import service as outbox
from app.modules.outbox.models import OutboxMessage
from app.modules.portal.models import PortalLink
from app.modules.requests.models import DocumentRequest
from app.workers.tasks import emails as email_tasks
from tests.factories import (
    make_client,
    make_firm,
    make_request,
    make_request_item,
    make_staff,
    make_staff_session,
)
from tests.support import csrf_browser

REQUESTS = "/api/v1/requests"


class _FailingSender:
    def __init__(self, error: type[EmailError]) -> None:
        self.error = error
        self.sent: list[EmailMessage] = []

    def send(self, message: EmailMessage) -> None:
        self.sent.append(message)
        raise self.error("smtp delivery failed (test)")


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    get_settings.cache_clear()
    return create_app()


@pytest.fixture
def enqueued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[UUID, UUID]]:
    calls: list[tuple[UUID, UUID]] = []

    def record(firm_id: UUID, message_id: UUID, *_delay: object) -> bool:
        calls.append((firm_id, message_id))
        return True

    monkeypatch.setattr(email_tasks, "enqueue_email", record)
    return calls


def _browser(app: FastAPI, firm_id: UUID) -> TestClient:
    staff_id = make_staff(firm_id, "staff")
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, staff_id, token_hash=hash_token(token), mfa_verified=True)
    browser = csrf_browser(app)
    browser.cookies.set("cf_session", token)
    return browser


def _draft(firm_id: UUID, client_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {"due_date": datetime.now(UTC).date() + timedelta(days=10)}
    staff_id = make_staff(firm_id, "staff")
    request_id = make_request(firm_id, client_id, staff_id, **(values | overrides))
    make_request_item(firm_id, request_id)
    return request_id


@pytest.fixture
def firm_id(db: Connection) -> UUID:
    return make_firm(name='Smith, "Jones" & Co')


@pytest.fixture
def staff(app: FastAPI, firm_id: UUID) -> TestClient:
    return _browser(app, firm_id)


@pytest.fixture
def client_id(firm_id: UUID) -> UUID:
    return make_client(firm_id, email="alice@example.com")


def _emails(firm_id: UUID) -> list[OutboxMessage]:
    with tenant_session(firm_id) as db:
        return list(db.scalars(select(OutboxMessage).order_by(OutboxMessage.created_at)))


def _queued(staff: TestClient, firm_id: UUID, client_id: UUID) -> OutboxMessage:
    request_id = _draft(firm_id, client_id)
    assert staff.post(f"{REQUESTS}/{request_id}/send").status_code == 200
    (row,) = [row for row in _emails(firm_id) if row.request_id == request_id]
    return row


def _age(firm_id: UUID, message_id: UUID, age: timedelta) -> None:
    with tenant_session(firm_id) as db:
        db.execute(
            update(OutboxMessage)
            .where(OutboxMessage.id == message_id)
            .values(created_at=datetime.now(UTC) - age)
        )


def test_send_enqueues_the_task_after_commit(
    staff: TestClient, firm_id: UUID, client_id: UUID, enqueued: list[tuple[UUID, UUID]]
) -> None:
    row = _queued(staff, firm_id, client_id)

    assert enqueued == [(firm_id, row.id)]


def test_a_retry_sends_the_identical_message(
    staff: TestClient, firm_id: UUID, client_id: UUID, enqueued: list[tuple[UUID, UUID]]
) -> None:
    row = _queued(staff, firm_id, client_id)
    failing = _FailingSender(EmailError)

    with pytest.raises(EmailError):
        outbox.deliver(firm_id, row.id, failing)
    assert _emails(firm_id)[0].status == "queued"
    working = FakeEmailSender()
    outbox.deliver(firm_id, row.id, working)

    assert working.sent == failing.sent  # link, body and idempotency key included
    assert _emails(firm_id)[0].status == "sent"


def test_delivering_twice_sends_once(
    staff: TestClient, firm_id: UUID, client_id: UUID, enqueued: list[tuple[UUID, UUID]]
) -> None:
    row = _queued(staff, firm_id, client_id)
    sender = FakeEmailSender()

    outbox.deliver(firm_id, row.id, sender)
    outbox.deliver(firm_id, row.id, sender)

    assert len(sender.sent) == 1


def test_a_refused_email_is_marked_failed(
    staff: TestClient, firm_id: UUID, client_id: UUID, enqueued: list[tuple[UUID, UUID]]
) -> None:
    row = _queued(staff, firm_id, client_id)

    outbox.deliver(firm_id, row.id, _FailingSender(EmailRejectedError))

    (after,) = _emails(firm_id)
    assert (after.status, after.error) == ("failed", "smtp delivery failed (test)")


def test_a_firm_name_cannot_add_a_recipient_or_sender(
    staff: TestClient, firm_id: UUID, client_id: UUID, enqueued: list[tuple[UUID, UUID]]
) -> None:
    row = _queued(staff, firm_id, client_id)
    sender = FakeEmailSender()

    outbox.deliver(firm_id, row.id, sender)

    assert '\\"Jones\\"' in sender.sent[0].sender
    assert sender.sent[0].sender.count("<") == 1


@pytest.mark.parametrize("change", ["rotate", "cancel", "email", "archive", "expire"])
def test_an_email_whose_link_stopped_working_is_not_sent(
    staff: TestClient,
    firm_id: UUID,
    client_id: UUID,
    enqueued: list[tuple[UUID, UUID]],
    change: str,
) -> None:
    row = _queued(staff, firm_id, client_id)
    request = f"{REQUESTS}/{row.request_id}"
    if change == "rotate":
        assert staff.post(f"{request}/portal-link").status_code == 200
    elif change == "cancel":
        assert staff.post(f"{request}/cancel").status_code == 200
    elif change == "email":
        body = {"email": "alice@new.example"}
        assert staff.patch(f"/api/v1/clients/{client_id}", json=body).status_code == 200
    elif change == "archive":
        url = f"/api/v1/clients/{client_id}/archive"
        assert staff.post(url, json={"cancel_open_requests": True}).status_code == 200
    else:
        with tenant_session(firm_id) as db:
            db.execute(update(PortalLink).values(expires_at=datetime.now(UTC)))
    sender = FakeEmailSender()

    outbox.deliver(firm_id, row.id, sender)

    assert sender.sent == []
    (old,) = [email for email in _emails(firm_id) if email.id == row.id]
    assert (old.status, old.error) == ("failed", "link_no_longer_works")


def test_a_day_old_email_is_dropped(
    staff: TestClient, firm_id: UUID, client_id: UUID, enqueued: list[tuple[UUID, UUID]]
) -> None:
    row = _queued(staff, firm_id, client_id)
    _age(firm_id, row.id, timedelta(hours=25))
    sender = FakeEmailSender()

    outbox.deliver(firm_id, row.id, sender)

    assert sender.sent == []
    assert (_emails(firm_id)[0].status, _emails(firm_id)[0].error) == ("failed", "expired")


def test_another_firm_cannot_deliver_the_email(
    staff: TestClient, firm_id: UUID, client_id: UUID, enqueued: list[tuple[UUID, UUID]]
) -> None:
    row = _queued(staff, firm_id, client_id)
    sender = FakeEmailSender()

    outbox.deliver(make_firm(), row.id, sender)

    assert sender.sent == []
    assert _emails(firm_id)[0].status == "queued"


def test_a_demo_firms_email_is_stored_and_never_sent(
    app: FastAPI, enqueued: list[tuple[UUID, UUID]]
) -> None:
    demo = make_firm(is_demo=True, demo_expires_at=datetime.now(UTC) + timedelta(hours=1))
    request_id = _draft(demo, make_client(demo))

    response = _browser(app, demo).post(f"{REQUESTS}/{request_id}/send")

    assert response.json()["email_status"] == "suppressed"
    assert [row.status for row in _emails(demo)] == ["suppressed"]
    assert enqueued == []


def test_one_address_gets_at_most_ten_link_emails_a_day(
    staff: TestClient, firm_id: UUID, client_id: UUID, enqueued: list[tuple[UUID, UUID]]
) -> None:
    row = _queued(staff, firm_id, client_id)
    url = f"{REQUESTS}/{row.request_id}/portal-link"
    for _ in range(9):
        assert staff.post(url).status_code == 200

    refused = staff.post(url)

    assert (refused.status_code, refused.json()["code"]) == (429, "rate_limited")
    assert len(_emails(firm_id)) == 10
    with tenant_session(firm_id) as db:  # the refused rotate revoked nothing
        live = db.scalars(select(PortalLink).where(PortalLink.revoked_at.is_(None))).all()
    assert len(live) == 1


def _create_body(client_id: UUID, **extra: Any) -> dict[str, Any]:
    return {
        "client_id": str(client_id),
        "title": "Q1 records",
        "due_date": (datetime.now(UTC).date() + timedelta(days=10)).isoformat(),
        "items": [{"title": "Bank statements", "expected_doc_type": "bank_statement"}],
    } | extra


def test_send_now_creates_a_sent_request_and_queues_its_email(
    staff: TestClient, firm_id: UUID, client_id: UUID, enqueued: list[tuple[UUID, UUID]]
) -> None:
    response = staff.post(REQUESTS, json=_create_body(client_id, send_now=True))

    assert response.status_code == 201, response.text
    request = response.json()["request"]
    assert request["status"] == "sent"
    assert request["sent_at"] is not None
    (row,) = _emails(firm_id)
    assert enqueued == [(firm_id, row.id)]
    sender = FakeEmailSender()
    outbox.deliver(firm_id, row.id, sender)
    assert "- Bank statements" in sender.sent[0].text
    assert "Q1 records" in sender.sent[0].html


def test_without_send_now_the_request_stays_a_draft(
    staff: TestClient, firm_id: UUID, client_id: UUID, enqueued: list[tuple[UUID, UUID]]
) -> None:
    response = staff.post(REQUESTS, json=_create_body(client_id))

    assert response.json()["request"]["status"] == "draft"
    assert _emails(firm_id) == []


def test_a_capped_send_now_creates_nothing(
    staff: TestClient, firm_id: UUID, client_id: UUID, enqueued: list[tuple[UUID, UUID]]
) -> None:
    for _ in range(10):
        assert staff.post(REQUESTS, json=_create_body(client_id, send_now=True)).status_code == 201

    refused = staff.post(REQUESTS, json=_create_body(client_id, send_now=True))

    assert refused.status_code == 429
    with tenant_session(firm_id) as db:
        assert len(db.scalars(select(DocumentRequest.id)).all()) == 10


def test_the_sweep_finds_only_old_queued_emails_across_firms(
    app: FastAPI,
    staff: TestClient,
    firm_id: UUID,
    client_id: UUID,
    enqueued: list[tuple[UUID, UUID]],
) -> None:
    stale = _queued(staff, firm_id, client_id)
    fresh = _queued(staff, firm_id, client_id)
    done = _queued(staff, firm_id, client_id)
    outbox.deliver(firm_id, done.id, FakeEmailSender())
    other = make_firm()
    other_row = _queued(_browser(app, other), other, make_client(other))
    for owner, row, age in (
        (firm_id, stale, timedelta(hours=1)),
        (firm_id, done, timedelta(hours=1)),
        (other, other_row, timedelta(minutes=20)),
    ):
        _age(owner, row.id, age)
    enqueued.clear()

    email_tasks.requeue_stale()

    assert enqueued == [(firm_id, stale.id), (other, other_row.id)]  # oldest first
    assert fresh.id != stale.id


def test_an_unreachable_broker_does_not_fail_the_send(
    staff: TestClient, firm_id: UUID, client_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreachable(**_options: object) -> None:
        raise email_tasks.OperationalError("broker down")

    monkeypatch.setattr(email_tasks.send_email, "apply_async", unreachable)

    row = _queued(staff, firm_id, client_id)

    assert row.status == "queued"


def test_the_longest_checklist_still_fits_the_outbox(
    staff: TestClient, firm_id: UUID, client_id: UUID, enqueued: list[tuple[UUID, UUID]]
) -> None:
    body = _create_body(client_id, send_now=True)
    body["title"] = "\U0001f4c4" * 200
    body["items"] = [{"title": "\U0001f4c4" * 200} for _ in range(50)]

    response = staff.post(REQUESTS, json=body)

    assert response.status_code == 201, response.text


@pytest.mark.usefixtures("enqueued")
def test_a_firm_at_its_cap_uses_up_no_address_quota(
    app: FastAPI,
    staff: TestClient,
    firm_id: UUID,
    client_id: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    firm_rate = outbox._FIRM_RATE
    monkeypatch.setattr(outbox, "_FIRM_RATE", parse_rate("1/d"))
    _queued(staff, firm_id, client_id)
    victim = make_client(firm_id, email="victim@example.com")
    for _ in range(10):
        response = staff.post(REQUESTS, json=_create_body(victim, send_now=True))
        assert response.status_code == 429

    monkeypatch.setattr(outbox, "_FIRM_RATE", firm_rate)
    other = make_firm()
    theirs = make_client(other, email="victim@example.com")
    response = _browser(app, other).post(REQUESTS, json=_create_body(theirs, send_now=True))

    assert response.status_code == 201, response.text


@pytest.mark.usefixtures("enqueued")
def test_link_emails_are_capped_across_all_firms(
    app: FastAPI,
    staff: TestClient,
    firm_id: UUID,
    client_id: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(outbox, "_TOTAL_RATE", parse_rate("1/d"))
    _queued(staff, firm_id, client_id)
    other = make_firm()
    body = _create_body(make_client(other), send_now=True)

    assert _browser(app, other).post(REQUESTS, json=body).status_code == 429


def test_plus_tags_share_one_address_quota(
    staff: TestClient,
    firm_id: UUID,
    enqueued: list[tuple[UUID, UUID]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(outbox, "_ADDRESS_RATE", parse_rate("1/d"))
    first = make_client(firm_id, email="jane+a@example.com")
    second = make_client(firm_id, email="jane+b@example.com")

    assert staff.post(REQUESTS, json=_create_body(first, send_now=True)).status_code == 201
    assert staff.post(REQUESTS, json=_create_body(second, send_now=True)).status_code == 429
