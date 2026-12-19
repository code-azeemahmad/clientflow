"""Recurring requests (FR-REQ-07, D-45): a simulated year, what the next request copies, every
reason to wait, stopping, and the scan. Real database (app role, RLS)."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi.testclient import TestClient
from freezegun import freeze_time
from sqlalchemy import Connection, delete, select, update

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.plans import ACTIVE_CLIENT_LIMITS, ACTIVE_SERIES_LIMITS
from app.core.ratelimit import parse_rate
from app.core.request_context import RequestMeta
from app.core.security import hash_token
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import User
from app.modules.auth.sessions import StaffContext
from app.modules.clients.models import Client
from app.modules.firms.models import Firm, Membership
from app.modules.notifications.models import Notification
from app.modules.outbox import service as outbox
from app.modules.outbox.models import OutboxMessage
from app.modules.recurrence import service as recurrence
from app.modules.reminders import service as reminders
from app.modules.requests import service as requests_service
from app.modules.requests.models import DocumentRequest, RequestItem, RequestSeries
from app.modules.requests.schemas import RequestCreate
from app.modules.requests.sending import send_on_create
from app.modules.templates.models import ChecklistTemplate, TemplateItem
from app.workers.tasks import emails as email_tasks
from app.workers.tasks import recurrence as recurrence_tasks
from tests.factories import (
    make_client,
    make_firm,
    make_staff,
    make_staff_session,
    make_template,
    make_template_item,
)
from tests.support import csrf_browser

START = date(2027, 1, 1)
CREATED = datetime(2027, 1, 4, 10, tzinfo=UTC)
Q2_OUT = datetime(2027, 6, 28, 9, tzinfo=UTC)  # a Monday, 3 days before 1 July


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
    """A quarterly request for January to March 2027, created and sent on 4 January."""

    def __init__(self, *, firm: dict[str, Any] | None = None, **body: Any) -> None:
        self.firm_id = make_firm(**({"timezone": "Europe/London"} | (firm or {})))
        self.staff_id = make_staff(self.firm_id, full_name="Jane Roe", email=f"{uuid4()}@roe.test")
        self.signed_in(datetime(2028, 1, 1, tzinfo=UTC))
        self.client_id = make_client(self.firm_id)
        self.template_id = make_template(self.firm_id)
        for position in range(2):
            make_template_item(
                self.firm_id, self.template_id, position, title=f"Document {position}"
            )
        token = uuid4().hex + uuid4().hex[:11]
        self.token = token
        self.body = {
            "client_id": str(self.client_id),
            "template_id": str(self.template_id),
            "title": "VAT return",
            "period_start": "2027-01-01",
            "due_date": "2027-04-14",
            "recurrence": {"every": "quarterly"},
            "send_now": True,
        } | body

    def signed_in(self, at: datetime) -> None:
        self.execute(update(User).where(User.id == self.staff_id).values(last_login_at=at))

    def browser(self) -> TestClient:
        make_staff_session(
            self.firm_id, self.staff_id, token_hash=hash_token(self.token), mfa_verified=True
        )
        browser = csrf_browser(create_app())
        browser.cookies.set("cf_session", self.token)
        return browser

    def create(self) -> None:

        staff = StaffContext(uuid4(), self.staff_id, self.firm_id, "owner", mfa_verified=True)
        data = RequestCreate.model_validate(self.body)
        with freeze_time(CREATED):
            send = send_on_create(staff, RequestMeta()) if data.send_now else None
            requests_service.create_request(staff, data, send)

    def series(self) -> RequestSeries:
        with tenant_session(self.firm_id) as db:
            return db.scalars(select(RequestSeries)).one()

    def requests(self) -> list[DocumentRequest]:
        with tenant_session(self.firm_id) as db:
            return list(db.scalars(select(DocumentRequest).order_by(DocumentRequest.period_start)))

    def items(self, request: DocumentRequest) -> list[RequestItem]:
        with tenant_session(self.firm_id) as db:
            return list(
                db.scalars(
                    select(RequestItem)
                    .where(RequestItem.request_id == request.id)
                    .order_by(RequestItem.position)
                )
            )

    def run_at(self, now: datetime) -> None:
        with freeze_time(now):
            recurrence.generate_next(self.firm_id, self.series().id)

    def execute(self, statement: Any) -> None:
        with tenant_session(self.firm_id) as db:
            db.execute(statement)

    def notifications(self) -> list[Notification]:
        with tenant_session(self.firm_id) as db:
            return list(db.scalars(select(Notification)))


@pytest.fixture
def case() -> Case:
    made = Case()
    made.create()
    return made


def test_a_year_of_a_quarterly_series_is_four_requests(case: Case, enqueued: list[UUID]) -> None:
    sent_on = []
    for day in range(361):  # to 31 December
        for hour in (3, 8, 9):
            now = datetime(2027, 1, 5, hour, tzinfo=UTC) + timedelta(days=day)
            before = len(enqueued)
            with freeze_time(now):
                for firm_id, series_id in recurrence.due_series(now):
                    recurrence.generate_next(firm_id, series_id)
                    recurrence.generate_next(firm_id, series_id)  # a repeated task
            if len(enqueued) > before:
                sent_on.append(now)

    assert sent_on == [
        datetime(2027, 6, 28, 8, tzinfo=UTC),  # 09:00 in British Summer Time
        datetime(2027, 9, 28, 8, tzinfo=UTC),
        datetime(2027, 12, 29, 9, tzinfo=UTC),
    ]
    made = case.requests()
    assert [(r.title, r.period_start, r.period_end, r.due_date) for r in made] == [
        ("VAT return: Jan-Mar 2027", START, date(2027, 3, 31), date(2027, 4, 14)),
        ("VAT return: Apr-Jun 2027", date(2027, 4, 1), date(2027, 6, 30), date(2027, 7, 14)),
        ("VAT return: Jul-Sep 2027", date(2027, 7, 1), date(2027, 9, 30), date(2027, 10, 14)),
        ("VAT return: Oct-Dec 2027", date(2027, 10, 1), date(2027, 12, 31), date(2028, 1, 14)),
    ]
    assert {r.status for r in made} == {"sent"}
    assert len(enqueued) == 4


def test_the_next_request_is_set_up_like_the_last(case: Case) -> None:
    colleague = make_staff(case.firm_id, "staff")
    case.execute(
        update(DocumentRequest).values(
            assigned_user_id=colleague,
            reminder_interval_days=7,
            overdue_interval_days=5,
            send_on_due_date=False,
            max_reminders=2,
            reminder_count=2,
        )
    )

    case.run_at(Q2_OUT)

    first, second = case.requests()
    assert second.assigned_user_id == colleague
    assert second.created_by == case.staff_id
    copied = ("reminder_interval_days", "overdue_interval_days", "send_on_due_date")
    assert [getattr(second, name) for name in copied] == [getattr(first, name) for name in copied]
    assert (second.max_reminders, second.reminder_count) == (2, 0)
    assert second.sent_at == Q2_OUT
    assert second.next_reminder_at is not None
    with tenant_session(case.firm_id) as db:
        event = db.scalars(select(AuditEvent).where(AuditEvent.entity_id == second.id)).one()
        email = db.scalars(select(OutboxMessage).where(OutboxMessage.request_id == second.id)).one()
    assert (event.action, event.actor_kind) == ("request.sent", "system")
    assert (email.kind, email.status) == ("request_initial", "queued")
    assert email.subject == "Documents needed by 14 Jul 2027: VAT return: Apr-Jun 2027"


def test_items_come_from_the_template_as_it_is_now(case: Case) -> None:
    case.execute(update(TemplateItem).where(TemplateItem.position == 0).values(title="New"))

    case.run_at(Q2_OUT)

    items = case.items(case.requests()[1])
    assert [(item.title, item.status) for item in items] == [
        ("New", "missing"),
        ("Document 1", "missing"),
    ]


def test_an_archived_template_repeats_the_last_requests_items(case: Case) -> None:
    case.execute(update(RequestItem).values(status="accepted"))
    case.execute(update(ChecklistTemplate).values(is_archived=True))
    case.execute(update(TemplateItem).values(title="Changed"))

    case.run_at(Q2_OUT)

    items = case.items(case.requests()[1])
    assert [(item.title, item.status) for item in items] == [
        ("Document 0", "missing"),
        ("Document 1", "missing"),
    ]


def test_ad_hoc_items_repeat_too() -> None:
    case = Case(template_id=None, items=[{"title": "Bank statement", "required": False}])
    case.create()

    case.run_at(Q2_OUT)

    (item,) = case.items(case.requests()[1])
    assert (item.title, item.required) == ("Bank statement", False)


def test_cancelling_one_request_skips_only_that_period(case: Case) -> None:
    case.execute(update(DocumentRequest).values(status="cancelled"))

    case.run_at(Q2_OUT)

    assert [request.status for request in case.requests()] == ["cancelled", "sent"]


def test_a_draft_first_request_does_not_stop_the_series() -> None:
    case = Case(send_now=False)
    case.create()

    case.run_at(Q2_OUT)

    assert [request.status for request in case.requests()] == ["draft", "sent"]


@pytest.mark.parametrize(
    "now",
    [
        Q2_OUT - timedelta(days=3),  # Friday: 6 days before 1 July
        Q2_OUT.replace(hour=4),
        Q2_OUT.replace(hour=20),
    ],
)
def test_not_before_its_day_or_outside_working_hours(case: Case, now: datetime) -> None:
    case.run_at(now)

    assert len(case.requests()) == 1


@pytest.mark.parametrize(
    "change",
    [
        update(RequestSeries).values(active=False),
        update(Client).values(archived_at=CREATED),
        update(Firm).values(deleted_at=CREATED),
        update(Firm).values(is_demo=True, demo_expires_at=CREATED),
    ],
)
def test_a_late_task_checks_again(case: Case, change: Any) -> None:
    case.execute(change)

    case.run_at(Q2_OUT)

    assert len(case.requests()) == 1


def test_past_the_email_caps_nothing_is_created_until_there_is_room(
    case: Case, monkeypatch: pytest.MonkeyPatch, enqueued: list[UUID]
) -> None:
    enqueued.clear()
    with monkeypatch.context() as patched:
        patched.setattr(outbox, "_FIRM_RATE", parse_rate("1/d"))  # used up by the first
        case.run_at(Q2_OUT)
    assert len(case.requests()) == 1
    assert case.series().next_period_start == date(2027, 7, 1)
    assert (enqueued, case.notifications()) == ([], [])

    case.run_at(Q2_OUT + timedelta(hours=1))

    assert len(case.requests()) == 2


def test_a_delay_by_the_daily_limits_is_told_once_from_the_second_working_day(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(outbox, "_FIRM_RATE", parse_rate("1/d"))
    case.run_at(Q2_OUT + timedelta(hours=5))
    assert case.notifications() == []

    case.run_at(Q2_OUT + timedelta(days=1))
    case.run_at(Q2_OUT + timedelta(days=1, hours=1))

    (note,) = case.notifications()
    assert (note.kind, note.user_id) == ("recurrence_delayed", case.staff_id)


def test_automatic_emails_leave_room_for_staff(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbox, "_AUTOMATIC_FIRM_RATE", parse_rate("1/d"))
    case.run_at(Q2_OUT)
    second = case.requests()[1]
    with freeze_time(Q2_OUT + timedelta(days=7)):  # its reminder is automatic too: no room
        reminders.send_due(case.firm_id, second.id)
    assert case.requests()[1].reminder_count == 0

    rotated = case.browser().post(f"/api/v1/requests/{second.id}/portal-link")

    assert rotated.status_code == 200, rotated.text


def test_a_series_pauses_while_nobody_signs_in(case: Case) -> None:
    case.signed_in(Q2_OUT - timedelta(days=91))
    case.run_at(Q2_OUT)
    assert len(case.requests()) == 1

    case.signed_in(Q2_OUT + timedelta(days=1))
    case.run_at(Q2_OUT + timedelta(days=1))

    assert len(case.requests()) == 2


def test_a_full_plan_delays_the_request_and_tells_staff_once(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    case.execute(update(DocumentRequest).values(status="complete"))
    with monkeypatch.context() as patched:
        patched.setitem(ACTIVE_CLIENT_LIMITS, "trial", 0)
        case.run_at(Q2_OUT)
        case.execute(update(Notification).values(read_at=Q2_OUT))
        case.run_at(Q2_OUT + timedelta(hours=1))

    assert len(case.requests()) == 1
    (note,) = case.notifications()
    assert (note.kind, note.user_id) == ("recurrence_blocked", case.staff_id)
    assert note.link_path == f"/requests/{case.requests()[0].id}"

    case.run_at(Q2_OUT + timedelta(days=30))  # 28 July, past the planned 14 July

    late = case.requests()[1]
    assert (late.period_end, late.due_date) == (date(2027, 6, 30), date(2027, 8, 4))


def test_a_send_day_at_the_weekend_moves_to_monday() -> None:
    case = Case(recurrence={"every": "quarterly", "lead_days": 5})  # Saturday 26 June
    case.create()

    for day in (25, 26, 27):
        case.run_at(datetime(2027, 6, day, 9, tzinfo=UTC))
    assert len(case.requests()) == 1
    case.run_at(Q2_OUT)

    assert len(case.requests()) == 2


def test_a_firm_ahead_of_utc_is_served_on_its_own_morning() -> None:
    case = Case(firm={"timezone": "Pacific/Auckland"})
    case.create()
    now = datetime(2027, 6, 27, 21, tzinfo=UTC)  # Monday 28 June, 09:00 there

    with freeze_time(now):
        assert (case.firm_id, case.series().id) in recurrence.due_series(now)
    case.run_at(now)

    assert len(case.requests()) == 2


def test_a_member_who_left_is_replaced(case: Case) -> None:
    owner = make_staff(case.firm_id, "owner")
    case.execute(
        update(User).where(User.id == owner).values(last_login_at=datetime(2028, 1, 1, tzinfo=UTC))
    )
    case.execute(update(DocumentRequest).values(assigned_user_id=case.staff_id))
    case.execute(delete(Membership).where(Membership.user_id == case.staff_id))

    case.run_at(Q2_OUT)

    second = case.requests()[1]
    assert (second.created_by, second.assigned_user_id) == (owner, None)


def test_a_demo_firms_next_request_is_created_and_not_emailed(enqueued: list[UUID]) -> None:
    case = Case(firm={"is_demo": True, "demo_expires_at": datetime(2028, 1, 1, tzinfo=UTC)})
    case.create()

    case.run_at(Q2_OUT)

    assert len(case.requests()) == 2
    assert enqueued == []


# --- the API --------------------------------------------------------------------------------------


def _current_body() -> dict[str, Any]:
    """The same request around today, so the API's clock fits."""
    today = datetime.now(UTC).date()
    return {
        "period_start": today.replace(day=1).isoformat(),
        "due_date": (today.replace(day=1) + timedelta(days=40)).isoformat(),
        "recurrence": {"every": "monthly", "lead_days": 5},
        "send_now": False,
    }


def test_create_and_stop_through_the_api() -> None:
    case = Case(**_current_body())
    browser = case.browser()

    created = browser.post("/api/v1/requests", json=case.body)

    assert created.status_code == 201, created.text
    request = created.json()["request"]
    series = case.series()
    assert request["title"].startswith("VAT return: ")
    assert request["period_end"] is not None
    assert request["recurrence"] == {
        "every": "monthly",
        "lead_days": 5,
        "active": True,
        "next_send_on": (series.next_period_start - timedelta(days=5)).isoformat(),
    }
    url = f"/api/v1/requests/{request['id']}/stop-recurrence"
    for _ in range(2):  # stopping again changes nothing
        stopped = browser.post(url)
        assert stopped.status_code == 200, stopped.text
        assert stopped.json()["request"]["recurrence"]["active"] is False
        assert stopped.json()["request"]["recurrence"]["next_send_on"] is None
        assert stopped.json()["request"]["status"] == "draft"
    with tenant_session(case.firm_id) as db:
        events = db.execute(
            select(AuditEvent.action, AuditEvent.actor_id, AuditEvent.metadata_).order_by(
                AuditEvent.id
            )
        ).all()
    assert [tuple(event) for event in events if "recurrence" in event.action] == [
        (
            "request.recurrence_started",
            case.staff_id,
            {"series_id": str(series.id), "every": "monthly"},
        ),
        ("request.recurrence_stopped", case.staff_id, {"series_id": str(series.id)}),
    ]


def test_lists_running_series_the_next_to_go_out_first(case: Case) -> None:
    case.run_at(Q2_OUT)
    case.body |= {"title": "Payroll", "recurrence": {"every": "monthly"}, "send_now": False}
    case.body |= {"due_date": "2027-02-14"}
    case.create()
    other = Case()  # another firm's
    other.create()
    browser = case.browser()

    listed = browser.get("/api/v1/requests/recurring")

    assert listed.status_code == 200
    assert listed.headers["Cache-Control"] == "no-store"
    first, second = listed.json()["items"]
    assert (first["title"], first["every"], first["next_send_on"]) == (
        "Payroll: Jan 2027",
        "monthly",
        "2027-02-26",
    )
    latest = case.requests()[-1]  # not the first request of that series
    assert second == {
        "request_id": str(latest.id),
        "title": latest.title,
        "client": {"id": str(case.client_id), "display_name": second["client"]["display_name"]},
        "every": "quarterly",
        "next_send_on": "2027-09-28",
    }
    assert "2027" in latest.title

    stopped = browser.post(f"/api/v1/requests/{latest.id}/stop-recurrence")

    assert stopped.status_code == 200
    (left,) = browser.get("/api/v1/requests/recurring").json()["items"]
    assert left["title"] == "Payroll: Jan 2027"


def test_a_one_off_request_has_no_recurrence_to_stop() -> None:
    case = Case(**(_current_body() | {"recurrence": None}))
    browser = case.browser()
    request = browser.post("/api/v1/requests", json=case.body).json()["request"]
    assert (request["title"], request["recurrence"]) == ("VAT return", None)

    refused = browser.post(f"/api/v1/requests/{request['id']}/stop-recurrence")

    assert (refused.status_code, refused.json()["code"]) == (409, "request_not_recurring")


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"period_start": None}, "recurrence_needs_period"),
        ({"period_end": "2099-12-31"}, "period_mismatch"),
        ({"due_date": (datetime.now(UTC) + timedelta(days=200)).date().isoformat()}, None),
        (
            {
                "period_start": (datetime.now(UTC) - timedelta(days=80)).date().isoformat(),
                "due_date": (datetime.now(UTC) + timedelta(days=5)).date().isoformat(),
            },
            "period_too_old",
        ),
        ({"title": "x" * 195}, "title_too_long"),
        ({"recurrence": {"every": "weekly"}}, "literal_error"),
        ({"recurrence": {"every": "monthly", "lead_days": 31}}, "less_than_equal"),
        ({"recurrence": {"every": "monthly", "until": "x"}}, "extra_forbidden"),
    ],
)
def test_refused_recurrences(change: dict[str, Any], code: str | None) -> None:
    case = Case(**(_current_body() | change))

    response = case.browser().post("/api/v1/requests", json=case.body)

    assert response.status_code == 422
    assert (code or "due_date_outside_period") in response.text
    assert case.requests() == []


@pytest.mark.parametrize("limit", ["firm", "client"])
def test_a_firm_or_client_can_have_only_so_many_series(
    monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    if limit == "firm":
        monkeypatch.setitem(ACTIVE_SERIES_LIMITS, "trial", 1)
    else:
        monkeypatch.setattr(requests_service, "MAX_SERIES_PER_CLIENT", 1)
    case = Case(**_current_body())
    browser = case.browser()
    assert browser.post("/api/v1/requests", json=case.body).status_code == 201

    refused = browser.post("/api/v1/requests", json=case.body)

    assert (refused.status_code, refused.json()["code"]) == (409, "recurrence_limit_reached")
    assert len(case.requests()) == 1


# --- the scan -------------------------------------------------------------------------------------


def test_the_scan_queues_one_task_per_due_series(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    queued: list[tuple[str, str]] = []
    monkeypatch.setattr(
        recurrence_tasks.generate_one, "apply_async", lambda args, **_options: queued.append(args)
    )

    with freeze_time(Q2_OUT):
        recurrence_tasks.generate_due()

    assert queued == [(str(case.firm_id), str(case.series().id))]


def test_the_scan_stops_when_the_broker_is_down(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = Case()
    other.create()
    attempts: list[object] = []

    def unreachable(**options: object) -> None:
        attempts.append(options)
        raise recurrence_tasks.OperationalError("broker down")

    monkeypatch.setattr(recurrence_tasks.generate_one, "apply_async", unreachable)

    with freeze_time(Q2_OUT):
        recurrence_tasks.generate_due()

    assert len(attempts) == 1
