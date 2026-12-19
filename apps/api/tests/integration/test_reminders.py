"""The reminder engine (D-44): a simulated month, every reason not to send, the manual nudge and
the scan function. Real database (app role, RLS)."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from freezegun import freeze_time
from sqlalchemy import Connection, delete, select, text, update

from app.core.config import get_settings
from app.core.db import system_session, tenant_session
from app.core.errors import ForbiddenError
from app.core.ratelimit import parse_rate
from app.core.request_context import RequestMeta
from app.core.security import hash_token
from app.integrations.email.base import EmailMessage
from app.integrations.email.fake import FakeEmailSender
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.auth.sessions import StaffContext
from app.modules.clients.models import Client
from app.modules.firms.models import Membership
from app.modules.outbox import service as outbox
from app.modules.outbox.models import OutboxMessage
from app.modules.reminders import service as reminders
from app.modules.requests import items, sending
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.requests.schemas import ItemUpdate
from app.workers.tasks import emails as email_tasks
from app.workers.tasks import reminders as reminder_tasks
from tests.factories import (
    make_client,
    make_firm,
    make_request,
    make_request_item,
    make_staff,
    make_staff_session,
)
from tests.support import csrf_browser

MONDAY = datetime(2027, 3, 1, 10, tzinfo=UTC)
DUE = date(2027, 3, 15)
META = RequestMeta()


@pytest.fixture(autouse=True)
def _app_settings(db: Connection, valkey_client: redis.Redis) -> Iterator[None]:
    get_settings.cache_clear()
    yield


@pytest.fixture(autouse=True)
def enqueued(monkeypatch: pytest.MonkeyPatch) -> list[UUID]:
    calls: list[UUID] = []

    def record(_firm_id: UUID, message_id: UUID, *_delay: object) -> bool:
        calls.append(message_id)
        return True

    monkeypatch.setattr(email_tasks, "enqueue_email", record)
    return calls


class Case:
    """A request sent on Monday 1 March 2027, 10:00 in London, due two weeks later."""

    def __init__(self, *, firm: dict[str, Any] | None = None, **request: Any) -> None:
        self.firm_id = make_firm(**({"timezone": "Europe/London"} | (firm or {})))
        self.staff_id = make_staff(self.firm_id, full_name="Jane Roe", email=f"{uuid4()}@roe.test")
        self.staff = StaffContext(uuid4(), self.staff_id, self.firm_id, "owner", mfa_verified=True)
        self.client_id = make_client(self.firm_id)
        self.request_id = make_request(
            self.firm_id, self.client_id, self.staff_id, title="Q1", **({"due_date": DUE} | request)
        )
        self.items = [
            make_request_item(self.firm_id, self.request_id, position, title=f"Document {position}")
            for position in range(2)
        ]
        with freeze_time(MONDAY):
            sending.send_request(self.staff, self.request_id, META)

    def request(self) -> DocumentRequest:
        with tenant_session(self.firm_id) as db:
            return db.scalars(select(DocumentRequest)).one()

    def change(self, **values: Any) -> None:
        with tenant_session(self.firm_id) as db:
            db.execute(update(DocumentRequest).values(**values))

    def set_items(self, status: str, *item_ids: UUID, note: str | None = None) -> None:
        with tenant_session(self.firm_id) as db:
            db.execute(
                update(RequestItem)
                .where(RequestItem.id.in_(item_ids or self.items))
                .values(status=status, status_note=note)
            )

    def run_at(self, now: datetime) -> None:
        with freeze_time(now):
            reminders.send_due(self.firm_id, self.request_id)

    def reminders(self) -> list[OutboxMessage]:
        with tenant_session(self.firm_id) as db:
            return list(db.scalars(select(OutboxMessage).where(OutboxMessage.kind == "reminder")))

    def deliver(self, monkeypatch: pytest.MonkeyPatch) -> EmailMessage:
        """Send the one reminder now, whatever time the tests run at."""
        monkeypatch.setattr(outbox, "is_working_time", lambda *_args: True)
        (row,) = self.reminders()
        sender = FakeEmailSender()
        outbox.deliver(self.firm_id, row.id, sender)
        (message,) = sender.sent
        return message


def _at(day: int, hour: int = 9, minute: int = 0) -> datetime:
    return datetime(2027, 3, day, hour, minute, tzinfo=UTC)


def _simulate(case: Case, days: int) -> list[datetime]:
    """Scan every hour from the send on; returns when a reminder was queued."""
    sent = []
    for hour in range(days * 24):
        now = MONDAY + timedelta(hours=hour)
        count = case.request().reminder_count
        with freeze_time(now):
            for firm_id, request_id in reminders.due_requests(now):
                reminders.send_due(firm_id, request_id)
        if case.request().reminder_count > count:
            sent.append(now)
    return sent


def _mark_sent(case: Case) -> None:
    with tenant_session(case.firm_id) as db:
        db.execute(
            update(OutboxMessage)
            .where(OutboxMessage.status == "queued")
            .values(status="sent", sent_at=datetime.now(UTC))
        )


def test_a_month_of_reminders(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbox, "enforce_all", lambda *_args: None)  # real time: one day's caps
    case = Case(max_reminders=20)

    # Each email has gone out by the next scan.
    monkeypatch.setattr(outbox, "dispatch", lambda *_args: _mark_sent(case))

    sent = _simulate(case, days=30)

    # Every 3 days, on the due date (15th), then every 2; weekends move to Monday.
    expected = [_at(day) for day in (4, 8, 11, 15, 17, 19, 22, 24, 26)]
    assert sent == [*expected, _at(29, 8), _at(31, 8)]  # 09:00 in British Summer Time
    keys = {row.idempotency_key for row in case.reminders()}
    assert keys == {f"reminder:{case.request_id}:{n}" for n in range(1, 12)}


def test_reminders_stop_at_the_maximum(monkeypatch: pytest.MonkeyPatch) -> None:
    case = Case(max_reminders=2)
    monkeypatch.setattr(outbox, "dispatch", lambda *_args: _mark_sent(case))

    assert _simulate(case, days=20) == [_at(4), _at(8)]
    assert case.request().next_reminder_at is None


def test_reminders_stop_when_the_request_completes() -> None:
    case = Case()
    case.run_at(_at(4))
    case.set_items("received")
    for item_id in case.items:
        items.update_item(case.staff, case.request_id, item_id, ItemUpdate(status="accepted"), META)

    assert case.request().next_reminder_at is None
    case.run_at(_at(8))
    assert len(case.reminders()) == 1


def test_a_second_run_of_the_same_reminder_sends_nothing(enqueued: list[UUID]) -> None:
    case = Case()
    enqueued.clear()

    case.run_at(_at(4))
    case.run_at(_at(4, 9, 5))

    (row,) = case.reminders()
    assert enqueued == [row.id]


@pytest.mark.parametrize(
    "change",
    [
        {"status": "cancelled"},
        {"reminders_enabled": False},
        {"next_reminder_at": None},
        {"reminder_count": 6},
    ],
)
def test_the_task_checks_again_before_sending(change: dict[str, Any]) -> None:
    case = Case()
    case.change(**change)

    case.run_at(_at(4))

    assert case.reminders() == []


def test_a_scan_that_runs_late_waits_for_the_next_morning() -> None:
    case = Case()

    case.run_at(_at(5, 18))  # Friday evening

    assert case.reminders() == []
    assert case.request().next_reminder_at == _at(8)


def test_a_client_waiting_for_review_is_not_reminded() -> None:
    case = Case()
    case.set_items("received")

    case.run_at(_at(4))

    assert case.reminders() == []
    request = case.request()
    assert (request.reminder_count, request.next_reminder_at) == (0, _at(8))


def test_past_the_daily_caps_the_reminder_moves_to_the_next_working_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = Case()
    case.change(next_reminder_at=_at(5))  # a Friday
    monkeypatch.setattr(outbox, "_FIRM_RATE", parse_rate("1/d"))  # used up by the send

    case.run_at(_at(5))

    assert case.reminders() == []
    request = case.request()
    assert (request.reminder_count, request.next_reminder_at) == (0, _at(8))


def test_a_demo_firms_reminder_is_stored_and_never_sent(enqueued: list[UUID]) -> None:
    case = Case(firm={"is_demo": True, "demo_expires_at": datetime(2028, 1, 1, tzinfo=UTC)})

    case.run_at(_at(4))

    (row,) = case.reminders()
    assert row.status == "suppressed"
    assert len(row.template_context["items"]) == 2
    assert enqueued == []


def test_the_email_lists_what_is_missing_when_it_is_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    case = Case()
    case.run_at(_at(4))
    case.set_items("received", case.items[0])
    case.set_items("rejected", case.items[1], note="Wrong year.")

    message = case.deliver(monkeypatch)

    assert message.subject == "Reminder: 1 document still needed: Q1"
    assert "Document 0" not in message.text
    assert "- Document 1\n  Wrong year.\n" in message.text
    assert "The due date is 15 Mar 2027." in message.text
    assert "/p/" in message.text
    assert message.sender.startswith('"Jane Roe at ')
    assert message.unsubscribe == f"<mailto:{message.reply_to}?subject=Stop%20reminders%3A%20Q1>"


def test_an_overdue_reminder_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    case = Case()
    case.run_at(_at(17))

    assert "They were due on 15 Mar 2027." in case.deliver(monkeypatch).html


def test_a_reminder_with_nothing_left_to_ask_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    case = Case()
    case.run_at(_at(4))
    case.set_items("received")
    monkeypatch.setattr(outbox, "is_working_time", lambda *_args: True)

    outbox.deliver(case.firm_id, case.reminders()[0].id, FakeEmailSender())

    (row,) = case.reminders()
    assert (row.status, row.error) == ("suppressed", "nothing_to_remind")


def test_a_reminder_delayed_past_closing_time_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    case = Case()
    case.run_at(_at(4))
    monkeypatch.setattr(outbox, "is_working_time", lambda *_args: False)
    sender = FakeEmailSender()

    outbox.deliver(case.firm_id, case.reminders()[0].id, sender)

    assert sender.sent == []
    assert case.reminders()[0].status == "queued"


def test_a_reminder_delayed_on_friday_evening_goes_out_once_on_monday() -> None:
    case = Case(reminder_interval_days=1)
    case.change(next_reminder_at=_at(5, 16, 55))
    case.run_at(_at(5, 16, 55))
    (row,) = case.reminders()
    with tenant_session(case.firm_id) as db:  # created_at is the database's clock
        db.execute(
            update(OutboxMessage)
            .where(OutboxMessage.id == row.id)
            .values(created_at=_at(5, 16, 55))
        )
    sender = FakeEmailSender()

    with freeze_time(_at(5, 17, 1)):
        outbox.deliver(case.firm_id, row.id, sender)
    assert sender.sent == []
    assert case.request().next_reminder_at == _at(8)
    case.run_at(_at(8))  # the scan first, then the sweep, then the scan again
    with freeze_time(_at(8, 9, 2)):
        outbox.deliver(case.firm_id, row.id, sender)
    case.change(next_reminder_at=_at(8, 9, 5))
    case.run_at(_at(8, 9, 5))

    assert len(sender.sent) == 1
    assert len(case.reminders()) == 1
    request = case.request()
    assert (request.reminder_count, request.next_reminder_at) == (1, _at(9))


def test_an_archived_clients_reminder_is_not_sent() -> None:
    case = Case()
    with tenant_session(case.firm_id) as db:
        db.execute(update(Client).values(archived_at=_at(2)))

    case.run_at(_at(4))

    assert case.reminders() == []


def test_after_the_sender_leaves_an_owner_signs_the_reminder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = Case()
    make_staff(case.firm_id, "owner", full_name="Olu Owner")
    with tenant_session(case.firm_id) as db:
        db.execute(delete(Membership).where(Membership.user_id == case.staff_id))

    case.run_at(_at(4))

    assert case.deliver(monkeypatch).sender.startswith('"Olu Owner at ')


def test_the_assignee_signs_before_an_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    case = Case()
    make_staff(case.firm_id, "owner")
    assignee = make_staff(case.firm_id, "staff", full_name="Ada Assignee")
    case.change(assigned_user_id=assignee)
    with tenant_session(case.firm_id) as db:
        db.execute(delete(Membership).where(Membership.user_id == case.staff_id))

    case.run_at(_at(4))

    assert case.deliver(monkeypatch).sender.startswith('"Ada Assignee at ')


# --- the API: edits and the manual nudge --------------------------------------------------------


def _browser(case: Case) -> TestClient:
    app: FastAPI = create_app()
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(case.firm_id, case.staff_id, token_hash=hash_token(token), mfa_verified=True)
    browser = csrf_browser(app)
    browser.cookies.set("cf_session", token)
    return browser


@pytest.fixture
def case() -> Case:
    """Sent as above, then moved to today so the API's clock fits."""
    made = Case()
    now = datetime.now(UTC)
    made.change(sent_at=now, due_date=now.date() + timedelta(days=60))
    return made


def test_a_nudge_goes_out_at_once_and_restarts_the_interval(
    case: Case, enqueued: list[UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    case.change(next_reminder_at=datetime.now(UTC) + timedelta(minutes=1))
    enqueued.clear()

    response = _browser(case).post(f"/api/v1/requests/{case.request_id}/remind")

    assert response.status_code == 202, response.text
    request = case.request()
    assert request.next_reminder_at is not None
    assert request.next_reminder_at > datetime.now(UTC) + timedelta(days=2)
    body = response.json()
    assert body["email_status"] == "queued"
    assert datetime.fromisoformat(body["next_reminder_at"]) == request.next_reminder_at
    assert request.reminder_count == 0
    (row,) = case.reminders()
    assert enqueued == [row.id]
    with tenant_session(case.firm_id) as db:
        actions = db.scalars(
            select(AuditEvent.actor_id).where(AuditEvent.action == "request.reminder_requested")
        ).all()
    assert actions == [case.staff_id]
    monkeypatch.setattr(outbox, "is_working_time", lambda *_args: False)  # any hour will do
    sender = FakeEmailSender()
    outbox.deliver(case.firm_id, row.id, sender)
    assert len(sender.sent) == 1


def test_a_member_removed_meanwhile_cannot_nudge(case: Case) -> None:
    with tenant_session(case.firm_id) as db:
        db.execute(delete(Membership).where(Membership.user_id == case.staff_id))

    with pytest.raises(ForbiddenError):
        reminders.nudge(case.staff, case.request_id, META)

    assert case.reminders() == []


def test_one_nudge_an_hour(case: Case) -> None:
    browser = _browser(case)
    url = f"/api/v1/requests/{case.request_id}/remind"
    assert browser.post(url).status_code == 202

    refused = browser.post(url)

    assert (refused.status_code, refused.json()["code"]) == (429, "rate_limited")
    assert 3500 < int(refused.headers["Retry-After"]) <= 3601
    case.change(last_manual_nudge_at=datetime.now(UTC) - timedelta(hours=1))
    assert browser.post(url).status_code == 202


def test_a_nudge_past_the_daily_caps_is_refused(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(outbox, "_FIRM_RATE", parse_rate("1/d"))

    response = _browser(case).post(f"/api/v1/requests/{case.request_id}/remind")

    assert response.status_code == 429
    assert case.request().last_manual_nudge_at is None


@pytest.mark.parametrize(
    ("status", "code"),
    [
        ("draft", "request_not_sent"),
        ("cancelled", "request_closed"),
        ("complete", "request_closed"),
    ],
)
def test_only_open_requests_can_be_nudged(case: Case, status: str, code: str) -> None:
    case.change(status=status)

    response = _browser(case).post(f"/api/v1/requests/{case.request_id}/remind")

    assert (response.status_code, response.json()["code"]) == (409, code)


def test_nothing_to_nudge_about(case: Case) -> None:
    case.set_items("received")

    response = _browser(case).post(f"/api/v1/requests/{case.request_id}/remind")

    assert (response.status_code, response.json()["code"]) == (409, "nothing_to_remind")


def test_editing_a_sent_request_replans_its_reminder(case: Case) -> None:
    browser = _browser(case)
    url = f"/api/v1/requests/{case.request_id}"

    off = browser.patch(url, json={"reminders": {"enabled": False}})
    assert off.json()["request"]["next_reminder_at"] is None
    on = browser.patch(url, json={"reminders": {"enabled": True, "interval_days": 30}})
    later = datetime.fromisoformat(on.json()["request"]["next_reminder_at"])
    assert later > datetime.now(UTC) + timedelta(days=28)
    tomorrow = (datetime.now(UTC).date() + timedelta(days=1)).isoformat()
    sooner = browser.patch(url, json={"due_date": tomorrow}).json()["request"]["next_reminder_at"]
    assert datetime.fromisoformat(sooner) < later


# --- due_reminder_requests(p_now, p_limit) and the scan -------------------------------------------


def _due(now: datetime, limit: int = 100_000) -> list[UUID]:
    with system_session() as db:
        rows = db.execute(
            text("SELECT * FROM due_reminder_requests(:now, :n)"), {"now": now, "n": limit}
        ).all()
    return [row.request_id for row in rows]


def test_due_reminder_requests_across_firms_oldest_first() -> None:
    first, second, later = Case(), Case(), Case()
    first.change(next_reminder_at=_at(3))
    later.change(next_reminder_at=_at(4, 9, 1))

    assert _due(_at(4)) == [first.request_id, second.request_id]
    assert _due(_at(4), limit=1) == [first.request_id]


@pytest.mark.parametrize(
    "change",
    [{"reminders_enabled": False}, {"status": "complete"}, {"next_reminder_at": None}],
)
def test_due_reminder_requests_skips_requests_without_reminders(change: dict[str, Any]) -> None:
    case = Case()
    case.change(**change)

    assert _due(_at(4)) == []


@pytest.mark.parametrize(
    "firm_change", ["deleted_at = now()", "is_demo = true, demo_expires_at = '2020-01-01'"]
)
def test_due_reminder_requests_skips_firms_that_are_gone(firm_change: str) -> None:
    case = Case()
    with tenant_session(case.firm_id) as db:
        db.execute(
            text(f"UPDATE firms SET {firm_change} WHERE id = :id"),  # noqa: S608 - test literals
            {"id": case.firm_id},
        )

    assert _due(_at(4)) == []


def test_a_demo_turned_into_a_real_practice_keeps_its_reminders() -> None:
    case = Case(firm={"demo_expires_at": datetime(2020, 1, 1, tzinfo=UTC)})

    assert _due(_at(4)) == [case.request_id]


def test_the_scan_queues_one_task_per_due_request(monkeypatch: pytest.MonkeyPatch) -> None:
    case = Case()
    queued: list[tuple[str, str]] = []
    monkeypatch.setattr(
        reminder_tasks.send_one, "apply_async", lambda args, **_options: queued.append(args)
    )

    with freeze_time(_at(4)):
        reminder_tasks.scan_due()

    assert queued == [(str(case.firm_id), str(case.request_id))]


def test_the_scan_stops_when_the_broker_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    Case(), Case()
    attempts: list[object] = []

    def unreachable(**options: object) -> None:
        attempts.append(options)
        raise reminder_tasks.OperationalError("broker down")

    monkeypatch.setattr(reminder_tasks.send_one, "apply_async", unreachable)

    with freeze_time(_at(4)):
        reminder_tasks.scan_due()

    assert len(attempts) == 1
