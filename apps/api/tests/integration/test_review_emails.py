"""Emails about a review (D-43): "please replace" collects rejections, "all done" goes out once,
and both carry the request's live portal link. Real database (app role, RLS)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, delete, select, update

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.errors import UpstreamUnavailableError
from app.core.ratelimit import parse_rate
from app.core.security import hash_token
from app.integrations.email.base import EmailError, EmailMessage, EmailQuotaError
from app.integrations.email.fake import FakeEmailSender
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import User
from app.modules.firms.models import Membership
from app.modules.outbox import service as outbox
from app.modules.outbox.models import OutboxMessage
from app.modules.portal.models import PortalLink
from app.modules.requests.models import DocumentRequest, RequestItem
from app.workers.tasks import emails as email_tasks
from tests.factories import (
    make_client,
    make_firm,
    make_request,
    make_request_item,
    make_staff,
    make_staff_session,
)
from tests.integration.conftest import Mailpit
from tests.support import csrf_browser

REQUESTS = "/api/v1/requests"
ALICE = "alice@example.com"
NOTE = "This is February.\nPlease send March."


class _FailingSender:
    def __init__(self, error: type[EmailError]) -> None:
        self.error = error
        self.sent: list[EmailMessage] = []

    def send(self, message: EmailMessage) -> None:
        self.sent.append(message)
        raise self.error("not sent (test)")


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    get_settings.cache_clear()
    return create_app()


@pytest.fixture
def enqueued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[UUID, timedelta]]:
    calls: list[tuple[UUID, timedelta]] = []

    def record(_firm_id: UUID, message_id: UUID, delay: timedelta = timedelta(0)) -> bool:
        calls.append((message_id, delay))
        return True

    monkeypatch.setattr(email_tasks, "enqueue_email", record)
    return calls


class Case:
    """A sent request whose items have all been received, and a signed-in reviewer."""

    def __init__(self, app: FastAPI, *, items: int = 2, **firm: Any) -> None:
        self.firm_id = make_firm(name="Smith & Co", **firm)
        self.staff_id = make_staff(self.firm_id, "staff", full_name="Jane Roe")
        token = uuid4().hex + uuid4().hex[:11]
        make_staff_session(
            self.firm_id, self.staff_id, token_hash=hash_token(token), mfa_verified=True
        )
        self.staff: TestClient = csrf_browser(app)
        self.staff.cookies.set("cf_session", token)
        self.client_id = make_client(
            self.firm_id, email="alice@example.com", display_name="Alice <Ltd>"
        )
        self.request_id = make_request(
            self.firm_id,
            self.client_id,
            self.staff_id,
            title="Q1 records",
            due_date=datetime.now(UTC).date() + timedelta(days=10),
        )
        self.items = [
            make_request_item(self.firm_id, self.request_id, position, title=f"Document {position}")
            for position in range(items)
        ]
        self.url = f"{REQUESTS}/{self.request_id}"
        assert self.staff.post(f"{self.url}/send").status_code == 200
        self.set_items("received")

    def set_items(self, status: str, *items: UUID) -> None:
        with tenant_session(self.firm_id) as db:
            db.execute(
                update(RequestItem)
                .where(RequestItem.id.in_(items or self.items))
                .values(status=status)
            )

    def review(self, item: UUID, status: str, note: str | None = None) -> None:
        body = {"status": status} | ({"status_note": note} if note else {})
        response = self.staff.patch(f"{self.url}/items/{item}", json=body)
        assert response.status_code == 200, response.text

    def emails(self, kind: str) -> list[OutboxMessage]:
        with tenant_session(self.firm_id) as db:
            query = select(OutboxMessage).where(OutboxMessage.kind == kind)
            return list(db.scalars(query.order_by(OutboxMessage.created_at)))

    def deliver(self, row: OutboxMessage) -> list[EmailMessage]:
        sender = FakeEmailSender()
        outbox.deliver(self.firm_id, row.id, sender)
        return sender.sent

    def live_link(self) -> PortalLink:
        with tenant_session(self.firm_id) as db:
            return db.scalars(select(PortalLink).where(PortalLink.revoked_at.is_(None))).one()


@pytest.fixture
def case(app: FastAPI, enqueued: list[tuple[UUID, timedelta]]) -> Case:
    made = Case(app)
    enqueued.clear()
    return made


def _link(message: EmailMessage) -> str:
    return next(line for line in message.text.splitlines() if "/p/" in line)


def test_rejections_are_collected_into_one_email(
    case: Case, enqueued: list[tuple[UUID, timedelta]]
) -> None:
    case.review(case.items[1], "rejected", "Wrong year.")
    case.review(case.items[0], "rejected", NOTE)

    (row,) = case.emails("item_rejected")
    assert enqueued == [(row.id, timedelta(minutes=5))]
    (message,) = case.deliver(row)
    assert message.subject == "Please replace 2 documents: Q1 records"
    assert message.text.index("- Document 0") < message.text.index("- Document 1")
    assert "  This is February.\n  Please send March.\n" in message.text
    assert "This is February.<br>Please send March." in message.html
    assert "Alice &lt;Ltd&gt;" in message.html
    assert message.sender.startswith('"Jane Roe at Smith & Co via ClientFlow"')


def test_the_email_carries_the_link_the_client_already_has(case: Case) -> None:
    (initial,) = case.emails("request_initial")
    (first,) = case.deliver(initial)
    before = case.live_link()
    case.review(case.items[0], "rejected", NOTE)

    (message,) = case.deliver(case.emails("item_rejected")[0])

    assert message.subject == "Please replace: Document 0"
    assert _link(message) == _link(first)
    assert case.live_link().id == before.id


def test_a_link_replaced_while_collecting_is_the_one_sent(case: Case) -> None:
    case.review(case.items[0], "rejected", NOTE)
    assert case.staff.post(f"{case.url}/portal-link").status_code == 200

    (message,) = case.deliver(case.emails("item_rejected")[0])

    assert hash_token(_link(message).rsplit("/", 1)[1]) == case.live_link().token_hash


def test_an_expired_link_is_replaced_and_audited(case: Case) -> None:
    case.review(case.items[0], "rejected", NOTE)
    with tenant_session(case.firm_id) as db:
        db.execute(update(PortalLink).values(expires_at=datetime.now(UTC)))

    (message,) = case.deliver(case.emails("item_rejected")[0])

    live = case.live_link()
    assert live.expires_at > datetime.now(UTC)
    assert hash_token(_link(message).rsplit("/", 1)[1]) == live.token_hash
    with tenant_session(case.firm_id) as db:
        (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "portal.link_rotated"))
        assert (event.actor_kind, event.entity_type) == ("system", "request")


def test_items_settled_meanwhile_are_left_out(case: Case) -> None:
    case.review(case.items[0], "rejected", NOTE)
    case.review(case.items[1], "rejected", "Wrong year.")
    case.set_items("received", case.items[0])  # the client sent a new file

    (message,) = case.deliver(case.emails("item_rejected")[0])

    assert message.subject == "Please replace: Document 1"
    assert "Document 0" not in message.text


@pytest.mark.parametrize("change", ["received", "cancel"])
def test_nothing_is_sent_when_nothing_is_left_to_replace(case: Case, change: str) -> None:
    case.review(case.items[0], "rejected", NOTE)
    if change == "received":
        case.set_items("received", case.items[0])
    else:
        assert case.staff.post(f"{case.url}/cancel").status_code == 200

    assert case.deliver(case.emails("item_rejected")[0]) == []

    (row,) = case.emails("item_rejected")
    assert (row.status, row.error) == ("suppressed", "nothing_to_replace")


@pytest.mark.parametrize("change", ["email", "archive"])
def test_a_client_no_longer_at_that_address_gets_nothing(case: Case, change: str) -> None:
    case.review(case.items[0], "rejected", NOTE)
    url = f"/api/v1/clients/{case.client_id}"
    if change == "email":
        response = case.staff.patch(url, json={"email": "alice@new.example"})
    else:
        response = case.staff.post(f"{url}/archive", json={"cancel_open_requests": True})
    assert response.status_code == 200

    assert case.deliver(case.emails("item_rejected")[0]) == []

    (row,) = case.emails("item_rejected")
    assert (row.status, row.error) == ("failed", "link_no_longer_works")


def test_a_retry_is_identical_and_later_rejections_start_a_new_email(
    case: Case, enqueued: list[tuple[UUID, timedelta]]
) -> None:
    case.review(case.items[0], "rejected", NOTE)
    (row,) = case.emails("item_rejected")
    failing = _FailingSender(EmailError)
    with pytest.raises(EmailError):
        outbox.deliver(case.firm_id, row.id, failing)

    case.review(case.items[0], "rejected", "Another note.")
    case.review(case.items[1], "rejected", "Wrong year.")

    assert case.deliver(row) == failing.sent
    (second,) = [email for email in case.emails("item_rejected") if email.id != row.id]
    assert [call[0] for call in enqueued] == [row.id, second.id]
    (message,) = case.deliver(second)
    assert message.subject == "Please replace: Document 1"


def test_a_used_up_daily_quota_keeps_the_email_queued(case: Case) -> None:
    case.review(case.items[0], "rejected", NOTE)
    (row,) = case.emails("item_rejected")

    outbox.deliver(case.firm_id, row.id, _FailingSender(EmailQuotaError))

    assert case.emails("item_rejected")[0].status == "queued"
    assert len(case.deliver(row)) == 1


def test_completing_a_request_emails_the_client_once(
    case: Case, enqueued: list[tuple[UUID, timedelta]]
) -> None:
    case.review(case.items[0], "accepted")
    assert case.emails("request_complete") == []
    case.review(case.items[1], "accepted")

    (row,) = case.emails("request_complete")
    assert enqueued == [(row.id, timedelta(0))]
    (message,) = case.deliver(row)
    assert message.subject == "All done: Q1 records"
    assert hash_token(_link(message).rsplit("/", 1)[1]) == case.live_link().token_hash


def test_removing_the_last_open_item_completes_and_emails(case: Case) -> None:
    case.review(case.items[0], "accepted")
    assert case.staff.delete(f"{case.url}/items/{case.items[1]}").status_code == 204

    assert len(case.emails("request_complete")) == 1


@pytest.mark.parametrize("kind", ["request_initial", "item_rejected"])
def test_a_removed_member_gets_no_replies(case: Case, kind: str) -> None:
    case.review(case.items[0], "rejected", NOTE)
    with tenant_session(case.firm_id) as db:
        db.execute(delete(Membership).where(Membership.user_id == case.staff_id))

    (message,) = case.deliver(case.emails(kind)[0])

    assert message.reply_to is None
    assert "Reply to this email" not in message.text + message.html


@pytest.mark.parametrize("kind", ["request_initial", "item_rejected"])
def test_a_member_removed_between_attempts_does_not_change_the_email(case: Case, kind: str) -> None:
    case.review(case.items[0], "rejected", NOTE)
    (row,) = case.emails(kind)
    failing = _FailingSender(EmailError)
    with pytest.raises(EmailError):
        outbox.deliver(case.firm_id, row.id, failing)
    with tenant_session(case.firm_id) as db:
        db.execute(delete(Membership).where(Membership.user_id == case.staff_id))

    assert case.deliver(row) == failing.sent


def test_two_runs_at_once_send_the_same_email(case: Case) -> None:
    case.review(case.items[0], "rejected", NOTE)
    (row,) = case.emails("item_rejected")
    other: list[EmailMessage] = []

    class Overlapping(FakeEmailSender):
        def send(self, message: EmailMessage) -> None:
            super().send(message)
            other.extend(case.deliver(row))  # the second run, before this one finishes

    sender = Overlapping()
    outbox.deliver(case.firm_id, row.id, sender)

    assert sender.sent == other
    assert case.emails("item_rejected")[0].status == "sent"


def test_a_link_whose_token_cannot_be_rebuilt_is_replaced(case: Case) -> None:
    """E.g. `SECRET_KEY` was rotated since the link was emailed."""
    case.review(case.items[0], "rejected", NOTE)
    before = case.live_link().id
    with tenant_session(case.firm_id) as db:
        db.execute(update(PortalLink).values(token_hash=hash_token("from the old key")))

    (message,) = case.deliver(case.emails("item_rejected")[0])

    live = case.live_link()
    assert live.id != before
    assert hash_token(_link(message).rsplit("/", 1)[1]) == live.token_hash


def test_a_current_member_gets_the_replies(case: Case) -> None:
    case.review(case.items[0], "rejected", NOTE)
    with tenant_session(case.firm_id) as db:
        address = db.scalars(select(User.email).where(User.id == case.staff_id)).one()

    (message,) = case.deliver(case.emails("item_rejected")[0])

    assert message.reply_to == address
    assert "Reply to this email" in message.text


def test_past_the_daily_caps_the_review_is_saved_without_an_email(
    case: Case, enqueued: list[tuple[UUID, timedelta]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(outbox, "_FIRM_RATE", parse_rate("1/d"))  # used up by the send

    case.review(case.items[0], "rejected", NOTE)

    (row,) = case.emails("item_rejected")
    assert (row.status, row.error) == ("failed", "daily_email_limit")
    assert row.template_context["items"] == [{"title": "Document 0", "note": NOTE}]
    assert enqueued == []


def test_with_the_caps_unavailable_the_review_is_saved_without_an_email(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(*_args: object, **_options: object) -> None:
        raise UpstreamUnavailableError

    monkeypatch.setattr(outbox, "enforce_all", unavailable)

    case.review(case.items[0], "rejected", NOTE)

    (row,) = case.emails("item_rejected")
    assert (row.status, row.error) == ("failed", "email_limits_unavailable")


def test_a_demo_firms_review_emails_are_stored_and_never_sent(
    app: FastAPI, enqueued: list[tuple[UUID, timedelta]]
) -> None:
    demo = Case(app, is_demo=True, demo_expires_at=datetime.now(UTC) + timedelta(hours=1))

    demo.review(demo.items[0], "rejected", NOTE)
    demo.review(demo.items[1], "rejected", "Wrong year.")

    rows = demo.emails("item_rejected")
    assert [row.status for row in rows] == ["suppressed", "suppressed"]
    assert [len(row.template_context["items"]) for row in rows] == [1, 1]
    assert enqueued == []


def test_another_firm_cannot_deliver_a_review_email(case: Case) -> None:
    case.review(case.items[0], "rejected", NOTE)
    (row,) = case.emails("item_rejected")
    sender = FakeEmailSender()

    outbox.deliver(make_firm(), row.id, sender)

    assert sender.sent == []
    assert case.emails("item_rejected")[0].status == "queued"


def test_a_rejection_after_an_address_change_starts_a_new_email(case: Case) -> None:
    case.review(case.items[0], "rejected", NOTE)
    body = {"email": "alice@new.example"}
    url = f"/api/v1/clients/{case.client_id}"
    assert case.staff.patch(url, json=body).status_code == 200

    case.review(case.items[1], "rejected", "Wrong year.")

    old, new = sorted(case.emails("item_rejected"), key=lambda row: row.to_email != ALICE)
    assert case.deliver(old) == []
    (message,) = case.deliver(new)
    assert (message.to, message.subject) == ("alice@new.example", "Please replace: Document 1")


@pytest.mark.parametrize("character", ["\U0001f4c4", '"', "\\", "x\n"])
@pytest.mark.usefixtures("enqueued")
def test_the_longest_notes_still_fit_the_outbox(app: FastAPI, character: str) -> None:
    case = Case(app, items=50)
    with tenant_session(case.firm_id) as db:
        db.execute(update(RequestItem).values(title="\U0001f4c4" * 200))
        db.execute(update(DocumentRequest).values(title="\U0001f4c4" * 200))
    for item in case.items:
        case.review(item, "rejected", (character * 1000)[:1000])

    (message,) = case.deliver(case.emails("item_rejected")[0])

    assert "…" in message.text


def test_review_emails_arrive_in_mailpit(app: FastAPI, mailpit: Mailpit) -> None:
    case = Case(app)

    case.review(case.items[0], "rejected", NOTE)
    case.set_items("received", case.items[0])
    case.review(case.items[0], "accepted")
    case.review(case.items[1], "accepted")

    messages = {message["Subject"]: message for message in mailpit.messages()}
    due = outbox._day(datetime.now(UTC).date() + timedelta(days=10))
    initial = messages[f"Documents needed by {due}: Q1 records"]
    link = next(line for line in initial["Text"].splitlines() if "/p/" in line).strip()
    for subject in (*messages, "Please replace: Document 0", "All done: Q1 records"):
        message = messages[subject]
        assert [to["Address"] for to in message["To"]] == ["alice@example.com"]
        assert message["From"]["Name"] == "Jane Roe at Smith & Co via ClientFlow"
        assert link in message["Text"]
        assert link in message["HTML"]
    assert len(messages) == 3
