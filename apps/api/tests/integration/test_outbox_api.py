"""`GET /outbox` and `GET /outbox/{id}/preview` (FR-EML-03): the list, why an email was not sent,
and previews that never show the client's link. Real database (app role, RLS)."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, get_args
from uuid import UUID, uuid4

import pytest
import redis
from fastapi.testclient import TestClient
from sqlalchemy import Connection, select, update

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.request_context import RequestMeta
from app.core.security import hash_token, portal_token
from app.integrations.email.fake import FakeEmailSender
from app.main import create_app
from app.modules.auth.sessions import StaffContext
from app.modules.outbox import service as outbox
from app.modules.outbox.models import NotSentReason, OutboxMessage
from app.modules.outbox.schemas import ClientEmailKind
from app.modules.requests import items, sending
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.requests.schemas import ItemUpdate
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

OUTBOX = "/api/v1/outbox"
META = RequestMeta()
TITLE = "Bank <b>statement</b>"


@pytest.fixture(autouse=True)
def _app_settings(
    db: Connection, valkey_client: redis.Redis, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    get_settings.cache_clear()
    monkeypatch.setattr(email_tasks, "enqueue_email", lambda *_args: True)
    yield


class Case:
    """A request with one document, sent to the client."""

    def __init__(self, **firm: Any) -> None:
        self.firm_id = make_firm(**firm)
        self.staff_id = make_staff(self.firm_id, full_name="Jane Roe", email=f"{uuid4()}@roe.test")
        self.staff = StaffContext(uuid4(), self.staff_id, self.firm_id, "owner", mfa_verified=True)
        self.client_id = make_client(self.firm_id)
        self.request_id = make_request(
            self.firm_id,
            self.client_id,
            self.staff_id,
            title="Q1",
            due_date=datetime.now(UTC).date() + timedelta(days=14),
        )
        self.item_id = make_request_item(self.firm_id, self.request_id, title=TITLE)
        sending.send_request(self.staff, self.request_id, META)
        token = uuid4().hex + uuid4().hex[:11]
        make_staff_session(
            self.firm_id, self.staff_id, token_hash=hash_token(token), mfa_verified=True
        )
        self.browser: TestClient = csrf_browser(create_app())
        self.browser.cookies.set("cf_session", token)

    def reject(self) -> None:
        with tenant_session(self.firm_id) as db:
            db.execute(update(RequestItem).values(status="received"))
        changes = ItemUpdate(status="rejected", status_note="Wrong <i>year</i>.")
        items.update_item(self.staff, self.request_id, self.item_id, changes, META)

    def queue(self, kind: str) -> None:
        """Have the app store an email of this kind; sending the request stored the first."""
        if kind == "item_rejected":
            self.reject()
            return
        with tenant_session(self.firm_id) as db:
            request = db.get_one(DocumentRequest, self.request_id)
            if kind == "reminder":
                outbox.queue_reminder(db, request, self.staff_id, datetime.now(UTC))
            elif kind == "request_complete":
                outbox.queue_completion(db, request, self.staff_id)

    def deliver(self, kind: str) -> None:
        outbox.deliver(self.firm_id, self.email_id(kind), FakeEmailSender())

    def row(self, kind: str) -> OutboxMessage:
        with tenant_session(self.firm_id) as db:
            return db.scalars(select(OutboxMessage).where(OutboxMessage.kind == kind)).one()

    def emails(self, **params: Any) -> list[dict[str, Any]]:
        response = self.browser.get(OUTBOX, params=params)
        assert response.status_code == 200, response.text
        assert response.headers["Cache-Control"] == "no-store"
        found: list[dict[str, Any]] = response.json()["items"]
        return found

    def change(self, kind: str, /, **values: Any) -> None:
        with tenant_session(self.firm_id) as db:
            db.execute(update(OutboxMessage).where(OutboxMessage.kind == kind).values(**values))

    def email_id(self, kind: str) -> UUID:
        with tenant_session(self.firm_id) as db:
            return db.scalars(select(OutboxMessage.id).where(OutboxMessage.kind == kind)).one()

    def preview(self, kind: str) -> str:
        response = self.browser.get(f"{OUTBOX}/{self.email_id(kind)}/preview")
        assert response.status_code == 200, response.text
        return response.text


def test_lists_the_firms_emails() -> None:
    case = Case()
    Case()  # another firm's

    (email,) = case.emails()

    assert email.pop("created_at")
    assert email.pop("to_email").endswith("@example.com")
    assert email.pop("subject").endswith(": Q1")
    assert email == {
        "id": str(case.email_id("request_initial")),
        "request_id": str(case.request_id),
        "kind": "request_initial",
        "status": "queued",
        "reason": None,
        "sent_at": None,
    }


def test_the_request_page_gets_its_own_emails_newest_first() -> None:
    case = Case()
    case.queue("reminder")
    case.change("request_initial", created_at=datetime(2026, 1, 1, tzinfo=UTC))
    other = make_request(case.firm_id, case.client_id, case.staff_id)
    path = "/api/v1/requests"

    emails = case.browser.get(f"{path}/{case.request_id}").json()["emails"]

    assert [email["kind"] for email in emails] == ["reminder", "request_initial"]
    assert emails == case.emails()
    assert case.browser.get(f"{path}/{other}").json()["emails"] == []


def test_filters_by_status_and_pages() -> None:
    case = Case()
    case.reject()
    case.change("request_initial", status="sent")
    assert [email["kind"] for email in case.emails(status="sent")] == ["request_initial"]
    assert case.emails(status="failed") == []

    first = case.browser.get(OUTBOX, params={"limit": 1}).json()
    second = case.browser.get(OUTBOX, params={"limit": 1, "cursor": first["next_cursor"]}).json()

    assert {first["items"][0]["kind"], second["items"][0]["kind"]} == {
        "request_initial",
        "item_rejected",
    }
    assert second["next_cursor"] is None


@pytest.mark.parametrize(
    "params", [{"cursor": "nope"}, {"status": "lost"}, {"limit": 0}, {"to": "x"}]
)
def test_refuses_bad_queries(params: dict[str, Any]) -> None:
    assert Case().browser.get(OUTBOX, params=params).status_code == 422


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        *((code, code) for code in get_args(NotSentReason)),
        ("resend answered 422 (validation_error)", "refused"),
    ],
)
def test_says_why_an_email_was_not_sent(error: str, reason: str) -> None:
    case = Case()
    case.change("request_initial", status="failed", error=error)

    (email,) = case.emails()

    assert (email["status"], email["reason"]) == ("failed", reason)


KINDS = get_args(ClientEmailKind)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("state", ["queued", "sent", "expired"])
def test_a_preview_never_shows_the_link(kind: str, state: str) -> None:
    case = Case()
    case.queue(kind)
    if state == "sent":
        case.deliver(kind)
    elif state == "expired":
        case.change(kind, status="failed", error="expired")

    html = case.preview(kind)

    row = case.row(kind)
    assert row.status == ("failed" if state == "expired" else state)
    sources = {row.id, UUID(row.template_context.get("link_message_id", str(row.id)))}
    assert not [source for source in sources if portal_token(source) in html]
    assert "/p/" not in html
    assert "href" not in html
    assert "private link, not shown here" in html
    assert "Reply to this email" in html
    assert "<b>" not in html
    if kind != "request_complete":
        assert "Bank &lt;b&gt;statement&lt;/b&gt;" in html


@pytest.mark.parametrize("kind", KINDS)
def test_previews_after_the_staff_member_left_and_the_request_is_gone(kind: str) -> None:
    case = Case()
    case.queue(kind)
    case.change(kind, request_id=None, status="failed", error="link_no_longer_works")
    with tenant_session(case.firm_id) as db:
        context = case.row(kind).template_context | {"staff_id": str(uuid4())}
        db.execute(
            update(OutboxMessage).where(OutboxMessage.kind == kind).values(template_context=context)
        )

    assert "Reply to this email" not in case.preview(kind)


def test_a_sent_email_previews_what_it_said() -> None:
    case = Case()
    case.queue("reminder")
    case.deliver("reminder")
    with tenant_session(case.firm_id) as db:
        db.execute(update(RequestItem).values(title="Renamed"))

    html = case.preview("reminder")

    assert "Bank &lt;b&gt;" in html
    assert "Renamed" not in html


@pytest.mark.parametrize("kind", ["member_invite", "digest"])
def test_emails_for_staff_are_not_in_the_outbox(kind: str) -> None:
    case = Case()
    email_id = case.email_id("request_initial")
    case.change("request_initial", kind=kind)

    assert case.emails() == []
    assert case.browser.get(f"{OUTBOX}/{email_id}/preview").status_code == 404


def test_pages_through_emails_created_at_the_same_moment() -> None:
    case = Case()
    for kind in KINDS[1:]:
        case.queue(kind)
    with tenant_session(case.firm_id) as db:
        db.execute(update(OutboxMessage).values(created_at=datetime(2026, 12, 1, tzinfo=UTC)))

    seen: list[str] = []
    cursor: str | None = None
    for _ in KINDS:
        params = {"limit": 1} | ({"cursor": cursor} if cursor else {})
        page = case.browser.get(OUTBOX, params=params).json()
        seen += [email["kind"] for email in page["items"]]
        cursor = page["next_cursor"]

    assert cursor is None
    assert sorted(seen) == sorted(KINDS)


def test_a_preview_cannot_run_or_load_anything() -> None:
    case = Case()

    headers = case.browser.get(f"{OUTBOX}/{case.email_id('request_initial')}/preview").headers

    assert headers["Content-Type"].startswith("text/html")
    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff"
    policy = headers["Content-Security-Policy"]
    assert policy.startswith("sandbox; default-src 'none'")
    assert "allow-" not in policy


def test_an_email_not_sent_yet_previews_what_it_would_say_now() -> None:
    case = Case()
    case.reject()

    html = case.preview("item_rejected")

    assert "Wrong &lt;i&gt;year&lt;/i&gt;." in html
    with tenant_session(case.firm_id) as db:  # looking decides nothing
        row = db.scalars(select(OutboxMessage).where(OutboxMessage.kind == "item_rejected")).one()
        assert "items" not in row.template_context
        assert "can_reply" not in row.template_context


def test_an_email_with_nothing_left_to_say_still_previews() -> None:
    case = Case()
    case.reject()
    with tenant_session(case.firm_id) as db:
        db.execute(update(RequestItem).values(status="accepted"))

    assert "Jane Roe at " in case.preview("item_rejected")


def test_demo_emails_are_listed_as_suppressed_and_preview() -> None:
    case = Case(is_demo=True, demo_expires_at=datetime(2099, 1, 1, tzinfo=UTC))
    case.reject()

    assert {(email["status"], email["reason"]) for email in case.emails()} == {("suppressed", None)}
    assert "Bank &lt;b&gt;" in case.preview("request_initial")
    assert "Wrong &lt;i&gt;" in case.preview("item_rejected")


def test_an_unknown_email_is_not_found() -> None:
    assert Case().browser.get(f"{OUTBOX}/{uuid4()}/preview").status_code == 404
