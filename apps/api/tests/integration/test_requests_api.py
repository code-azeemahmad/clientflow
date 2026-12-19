"""Requests API (T3.5, docs/api.md "Requests and items"): real database (app role, RLS)."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Connection, select, update

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.security import hash_token
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.firms.models import Firm
from app.modules.requests.models import DocumentRequest
from app.modules.requests.status import recompute_status
from tests.factories import (
    make_client,
    make_firm,
    make_request,
    make_request_item,
    make_staff,
    make_staff_session,
    make_template,
    make_template_item,
)
from tests.support import csrf_browser

REQUESTS = "/api/v1/requests"
LONDON = ZoneInfo("Europe/London")


def _today() -> date:
    return datetime.now(LONDON).date()


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    get_settings.cache_clear()
    return create_app()


@pytest.fixture
def firm_id(db: Connection) -> UUID:
    return make_firm(timezone="Europe/London")


@pytest.fixture
def staff_id(firm_id: UUID) -> UUID:
    return make_staff(firm_id, "staff")


@pytest.fixture
def staff(app: FastAPI, firm_id: UUID, staff_id: UUID) -> TestClient:
    return _signed_in(app, firm_id, staff_id)


@pytest.fixture
def client_id(firm_id: UUID) -> UUID:
    return make_client(firm_id, display_name="Alice Archer", email="alice@example.com")


@pytest.fixture
def draft_request(firm_id: UUID, staff_id: UUID, client_id: UUID) -> UUID:
    return make_request(firm_id, client_id, staff_id)


def _signed_in(app: FastAPI, firm_id: UUID, user_id: UUID) -> TestClient:
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, user_id, token_hash=hash_token(token), mfa_verified=True)
    browser = csrf_browser(app)
    browser.cookies.set("cf_session", token)
    return browser


def _body(client_id: UUID, **changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "client_id": str(client_id),
        "title": "Q1 2026 bookkeeping",
        "due_date": (_today() + timedelta(days=14)).isoformat(),
        "items": [
            {"title": "Bank statements", "expected_doc_type": "bank_statement"},
            {"title": "Receipts", "required": False},
        ],
    }
    return body | changes


def _field_errors(response: Response) -> set[tuple[str, str]]:
    assert response.status_code == 422, response.text
    return {(error["field"], error["code"]) for error in response.json()["errors"]}


def _status(firm_id: UUID, request_id: UUID) -> str:
    with tenant_session(firm_id) as db:
        return db.scalar(select(DocumentRequest.status).where(DocumentRequest.id == request_id))  # type: ignore[return-value]


# --- create -----------------------------------------------------------------------------------


def test_create_makes_a_draft_with_the_items_given(
    staff: TestClient, client_id: UUID, staff_id: UUID
) -> None:
    response = staff.post(REQUESTS, json=_body(client_id, period_start="2026-01-01"))

    assert response.status_code == 201
    assert response.headers["Cache-Control"] == "no-store"
    detail = response.json()
    request = detail["request"]
    assert (request["status"], request["title"], request["created_by"]) == (
        "draft",
        "Q1 2026 bookkeeping",
        str(staff_id),
    )
    assert request["client"] == {"id": str(client_id), "display_name": "Alice Archer"}
    assert (request["period_start"], request["period_end"]) == ("2026-01-01", None)
    assert request["progress"] == {"done": 0, "total": 2}
    assert request["reminders"] == {
        "enabled": True,
        "interval_days": 3,
        "overdue_interval_days": 2,
        "send_on_due_date": True,
        "max_reminders": 6,
    }
    items = [(i["position"], i["title"], i["required"], i["status"]) for i in detail["items"]]
    assert items == [(0, "Bank statements", True, "missing"), (1, "Receipts", False, "missing")]


def test_reminders_left_out_follow_the_practices_defaults(
    staff: TestClient, firm_id: UUID, client_id: UUID
) -> None:
    with tenant_session(firm_id) as db:
        db.execute(update(Firm).values(reminder_defaults={"interval_days": 7, "max_reminders": 2}))

    body = _body(client_id, reminders={"max_reminders": 4})
    request = staff.post(REQUESTS, json=body).json()["request"]

    assert request["reminders"] == {
        "enabled": True,
        "interval_days": 7,
        "overdue_interval_days": 2,
        "send_on_due_date": True,
        "max_reminders": 4,
    }


def test_create_copies_the_templates_items_in_order(
    staff: TestClient, firm_id: UUID, client_id: UUID
) -> None:
    template = make_template(firm_id)
    make_template_item(firm_id, template, 1, title="Second", required=False)
    make_template_item(firm_id, template, 0, title="First", expected_doc_type="p60")
    body = _body(client_id, template_id=str(template))
    del body["items"]

    response = staff.post(REQUESTS, json=body)

    assert response.status_code == 201
    copied = [(i["title"], i["expected_doc_type"], i["required"]) for i in response.json()["items"]]
    assert copied == [("First", "p60", True), ("Second", "other", False)]


def test_later_template_edits_do_not_change_a_request(
    staff: TestClient, firm_id: UUID, client_id: UUID
) -> None:
    template = make_template(firm_id)
    make_template_item(firm_id, template, 0, title="Original")
    body = _body(client_id, template_id=str(template))
    del body["items"]
    request_id = staff.post(REQUESTS, json=body).json()["request"]["id"]

    staff.put(
        f"/api/v1/templates/{template}",
        json={"name": "Renamed", "items": [{"title": "Replaced"}]},
    )

    titles = [i["title"] for i in staff.get(f"{REQUESTS}/{request_id}").json()["items"]]
    assert titles == ["Original"]


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"title": ""}, ("title", "too_short")),
        ({"title": "Upload at evil.example"}, ("title", "value_error")),
        ({"items": []}, ("items", "too_short")),
        ({"items": [{"title": "x"}] * 51}, ("items", "too_long")),
        (
            {"items": [{"title": "x", "expected_doc_type": "crystal_ball"}]},
            ("items.0.expected_doc_type", "unknown_doc_type"),
        ),
        ({"template_id": str(uuid4())}, ("body", "template_or_items")),  # both
        ({"items": None}, ("body", "template_or_items")),  # neither
        ({"period_end": "2026-03-31"}, ("body", "period_order")),
        ({"period_start": "1999-12-31"}, ("body", "period_out_of_range")),
        (
            {"period_start": "2026-01-01", "period_end": "2101-01-01"},
            ("body", "period_out_of_range"),
        ),
        ({"period_start": "2026-04-01", "period_end": "2026-03-31"}, ("body", "period_order")),
        ({"reminders": {"interval_days": 0}}, ("reminders.interval_days", "greater_than_equal")),
        ({"reminders": {"max_reminders": 21}}, ("reminders.max_reminders", "less_than_equal")),
        ({"reminders": {"quiet": True}}, ("reminders.quiet", "extra_forbidden")),
        ({"recurrence": {"rule": "quarterly"}}, ("recurrence.every", "missing")),
        ({"send_now": "maybe"}, ("send_now", "bool_parsing")),
        ({"status": "sent"}, ("status", "extra_forbidden")),
    ],
)
def test_create_validates_every_field(
    staff: TestClient, client_id: UUID, change: dict[str, Any], error: tuple[str, str]
) -> None:
    body = {k: v for k, v in (_body(client_id) | change).items() if v is not None}

    assert error in _field_errors(staff.post(REQUESTS, json=body))


def test_the_due_date_may_be_today_in_the_firms_time_zone_but_not_earlier(
    staff: TestClient, client_id: UUID
) -> None:
    today = staff.post(REQUESTS, json=_body(client_id, due_date=_today().isoformat()))
    past = staff.post(
        REQUESTS, json=_body(client_id, due_date=(_today() - timedelta(days=1)).isoformat())
    )

    too_far = staff.post(
        REQUESTS, json=_body(client_id, due_date=(_today() + timedelta(days=6 * 366)).isoformat())
    )

    assert today.status_code == 201
    assert _field_errors(past) == {("due_date", "due_date_in_past")}
    assert _field_errors(too_far) == {("due_date", "due_date_too_far")}


def test_the_assignee_must_be_a_member_of_the_firm(
    staff: TestClient, firm_id: UUID, client_id: UUID
) -> None:
    colleague = make_staff(firm_id, "staff")
    outsider = make_staff(make_firm(), "owner")

    assigned = staff.post(REQUESTS, json=_body(client_id, assigned_user_id=str(colleague)))
    refused = staff.post(REQUESTS, json=_body(client_id, assigned_user_id=str(outsider)))

    assert assigned.json()["request"]["assigned_user_id"] == str(colleague)
    assert _field_errors(refused) == {("assigned_user_id", "not_a_member")}


def test_an_archived_client_gets_no_new_request(staff: TestClient, firm_id: UUID) -> None:
    archived = make_client(firm_id, archived_at=datetime.now(UTC))

    response = staff.post(REQUESTS, json=_body(archived))

    assert (response.status_code, response.json()["code"]) == (409, "client_archived")


def test_an_archived_template_cannot_be_used(
    staff: TestClient, firm_id: UUID, client_id: UUID
) -> None:
    template = make_template(firm_id, is_archived=True)
    body = _body(client_id, template_id=str(template))
    del body["items"]

    response = staff.post(REQUESTS, json=body)

    assert (response.status_code, response.json()["code"]) == (409, "template_archived")


@pytest.mark.parametrize("what", ["client", "template"])
def test_another_firms_client_or_template_is_not_found(
    staff: TestClient, firm_id: UUID, client_id: UUID, what: str
) -> None:
    other = make_firm()
    body = _body(client_id)
    if what == "client":
        body["client_id"] = str(make_client(other))
    else:
        del body["items"]
        body["template_id"] = str(make_template(other))

    response = staff.post(REQUESTS, json=body)

    assert response.status_code == 404
    with tenant_session(firm_id) as db:
        assert db.scalars(select(DocumentRequest.id)).all() == []


# --- plan limit -------------------------------------------------------------------------------


def _active_clients(firm_id: UUID, created_by: UUID, count: int) -> None:
    for _ in range(count):
        make_request(firm_id, make_client(firm_id), created_by, status="sent")


def test_a_new_client_is_refused_when_the_plans_active_clients_are_used(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID
) -> None:
    _active_clients(firm_id, staff_id, 10)  # trial: 10

    response = staff.post(REQUESTS, json=_body(client_id))

    assert response.status_code == 402
    assert (response.json()["code"], response.json()["limit"]) == ("plan_limit_exceeded", 10)


def test_an_already_active_client_can_get_more_requests_at_the_limit(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID
) -> None:
    _active_clients(firm_id, staff_id, 9)
    make_request(firm_id, client_id, staff_id, status="in_progress")

    assert staff.post(REQUESTS, json=_body(client_id)).status_code == 201


def test_drafts_complete_and_cancelled_requests_do_not_count(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID
) -> None:
    _active_clients(firm_id, staff_id, 9)
    for status in ("draft", "complete", "cancelled"):
        make_request(firm_id, make_client(firm_id), staff_id, status=status)

    assert staff.post(REQUESTS, json=_body(client_id)).status_code == 201


def test_a_bigger_plan_allows_more_active_clients(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID
) -> None:
    with tenant_session(firm_id) as db:
        db.get_one(Firm, firm_id).plan_code = "practice"
    _active_clients(firm_id, staff_id, 10)

    assert staff.post(REQUESTS, json=_body(client_id)).status_code == 201


def test_auth_me_reports_active_clients(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID
) -> None:
    make_request(firm_id, client_id, staff_id, status="sent")
    make_request(firm_id, client_id, staff_id, status="in_progress")  # same client: one
    _active_clients(firm_id, staff_id, 2)
    make_request(firm_id, make_client(firm_id), staff_id)  # draft: not active

    assert staff.get("/api/v1/auth/me").json()["usage"]["active_clients"] == 3


# --- list -------------------------------------------------------------------------------------


def test_list_is_ordered_by_due_date_and_paged(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID
) -> None:
    due = [date(2026, 5, 3), date(2026, 5, 1), date(2026, 5, 2), date(2026, 5, 2)]
    ids = [make_request(firm_id, client_id, staff_id, due_date=d) for d in due]

    first = staff.get(REQUESTS, params={"limit": 2}).json()
    second = staff.get(REQUESTS, params={"limit": 2, "cursor": first["next_cursor"]}).json()

    same_day = sorted([ids[2], ids[3]], key=str)
    expected = [ids[1], *same_day, ids[0]]
    assert [r["id"] for r in first["items"] + second["items"]] == [str(i) for i in expected]
    assert second["next_cursor"] is None
    assert first["items"][0]["client"] == {"id": str(client_id), "display_name": "Alice Archer"}


def test_list_filters_combine(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID
) -> None:
    other_client = make_client(firm_id)
    match = make_request(
        firm_id,
        client_id,
        staff_id,
        status="sent",
        due_date=date(2026, 5, 1),
        assigned_user_id=staff_id,
    )
    make_request(
        firm_id,
        client_id,
        staff_id,
        status="draft",
        due_date=date(2026, 5, 1),
        assigned_user_id=staff_id,
    )
    make_request(
        firm_id,
        other_client,
        staff_id,
        status="sent",
        due_date=date(2026, 5, 1),
        assigned_user_id=staff_id,
    )
    make_request(
        firm_id,
        client_id,
        staff_id,
        status="sent",
        due_date=date(2026, 6, 1),
        assigned_user_id=staff_id,
    )
    make_request(firm_id, client_id, staff_id, status="sent", due_date=date(2026, 5, 1))

    params = {
        "status": "sent",
        "client_id": str(client_id),
        "due_before": "2026-05-01",
        "assigned_to": str(staff_id),
    }
    items = staff.get(REQUESTS, params=params).json()["items"]

    assert [r["id"] for r in items] == [str(match)]


def test_list_shows_progress_and_overdue(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID
) -> None:
    late = make_request(
        firm_id, client_id, staff_id, status="sent", due_date=_today() - timedelta(days=1)
    )
    make_request_item(firm_id, late, 0, status="accepted")
    make_request_item(firm_id, late, 1, status="not_applicable")
    make_request_item(firm_id, late, 2, status="received")

    item = staff.get(REQUESTS).json()["items"][0]

    assert (item["progress"], item["overdue"]) == ({"done": 2, "total": 3}, True)


@pytest.mark.parametrize(
    "params",
    [
        {"status": "lost"},
        {"limit": 0},
        {"limit": 101},
        {"cursor": "nope"},
        {"cursor": "WyIyMDI2LTEzLTQwIiwieCJd"},  # ["2026-13-40","x"]
        {"due_before": "soon"},
        {"sort": "title"},
    ],
)
def test_list_validates_its_query(staff: TestClient, params: dict[str, Any]) -> None:
    assert staff.get(REQUESTS, params=params).status_code == 422


# --- read, edit, cancel -----------------------------------------------------------------------


def test_patch_changes_only_the_fields_sent(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID
) -> None:
    request_id = make_request(
        firm_id, client_id, staff_id, assigned_user_id=staff_id, due_date=_today()
    )
    new_due = (_today() + timedelta(days=7)).isoformat()

    response = staff.patch(
        f"{REQUESTS}/{request_id}",
        json={"due_date": new_due, "assigned_user_id": None, "reminders": {"enabled": False}},
    )

    assert response.status_code == 200
    request = response.json()["request"]
    assert (request["due_date"], request["assigned_user_id"], request["title"]) == (
        new_due,
        None,
        "Q1 bookkeeping",
    )
    assert (request["reminders"]["enabled"], request["reminders"]["interval_days"]) == (False, 3)


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"title": None}, ("body", "not_nullable")),
        ({"due_date": None}, ("body", "not_nullable")),
        ({"reminders": None}, ("body", "not_nullable")),
        ({"reminders": {"enabled": None}}, ("reminders", "not_nullable")),
        ({"client_id": str(uuid4())}, ("client_id", "extra_forbidden")),
        ({"status": "complete"}, ("status", "extra_forbidden")),
    ],
)
def test_patch_validates(
    staff: TestClient, draft_request: UUID, change: dict[str, Any], error: tuple[str, str]
) -> None:
    assert error in _field_errors(staff.patch(f"{REQUESTS}/{draft_request}", json=change))


def test_patch_refuses_a_past_due_date_but_keeps_an_unchanged_one(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID
) -> None:
    past = _today() - timedelta(days=3)
    request_id = make_request(firm_id, client_id, staff_id, due_date=past)

    same = staff.patch(
        f"{REQUESTS}/{request_id}", json={"due_date": past.isoformat(), "title": "New"}
    )
    earlier = staff.patch(
        f"{REQUESTS}/{request_id}", json={"due_date": (past - timedelta(days=1)).isoformat()}
    )

    assert same.status_code == 200
    assert _field_errors(earlier) == {("due_date", "due_date_in_past")}


@pytest.mark.parametrize("closed", ["complete", "cancelled"])
def test_a_closed_request_cannot_be_edited(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID, closed: str
) -> None:
    request_id = make_request(firm_id, client_id, staff_id, status=closed)

    response = staff.patch(f"{REQUESTS}/{request_id}", json={"title": "New"})

    assert (response.status_code, response.json()["code"]) == (409, "request_closed")


@pytest.mark.parametrize("status", ["draft", "sent", "in_progress"])
def test_cancel_stops_an_open_request(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID, status: str
) -> None:
    reminder = datetime.now(UTC) + timedelta(days=1)
    request_id = make_request(
        firm_id, client_id, staff_id, status=status, next_reminder_at=reminder
    )

    response = staff.post(f"{REQUESTS}/{request_id}/cancel")

    assert response.status_code == 200
    request = response.json()["request"]
    assert (request["status"], request["next_reminder_at"]) == ("cancelled", None)
    assert request["cancelled_at"] is not None
    with tenant_session(firm_id) as db:
        event = db.scalars(select(AuditEvent)).one()
    assert (event.action, event.actor_id, event.entity_id, event.metadata_) == (
        "request.cancelled",
        staff_id,
        request_id,
        {"from": status},
    )


def test_cancelling_twice_changes_nothing_and_complete_cannot_be_cancelled(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID
) -> None:
    cancelled_at = datetime(2026, 1, 5, tzinfo=UTC)
    cancelled = make_request(
        firm_id, client_id, staff_id, status="cancelled", cancelled_at=cancelled_at
    )
    complete = make_request(firm_id, client_id, staff_id, status="complete")

    again = staff.post(f"{REQUESTS}/{cancelled}/cancel")
    refused = staff.post(f"{REQUESTS}/{complete}/cancel")

    assert datetime.fromisoformat(again.json()["request"]["cancelled_at"]) == cancelled_at
    assert (refused.status_code, refused.json()["code"]) == (409, "request_closed")


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "", None),
        ("PATCH", "", {"title": "Mine now"}),
        ("POST", "/cancel", None),
    ],
)
def test_another_firms_request_is_not_found(
    staff: TestClient, method: str, path: str, body: dict[str, Any] | None
) -> None:
    other = make_firm()
    owner = make_staff(other, "owner")
    foreign = make_request(other, make_client(other), owner, status="sent")

    response = staff.request(method, f"{REQUESTS}/{foreign}{path}", json=body)

    assert response.status_code == 404
    with tenant_session(other) as db:
        row = db.execute(
            select(DocumentRequest.title, DocumentRequest.status).where(
                DocumentRequest.id == foreign
            )
        ).one()
    assert tuple(row) == ("Q1 bookkeeping", "sent")


def test_the_list_hides_other_firms_requests(staff: TestClient) -> None:
    other = make_firm()
    make_request(other, make_client(other), make_staff(other, "owner"))

    assert staff.get(REQUESTS).json()["items"] == []


# --- recompute_status against the database ----------------------------------------------------


def test_recompute_completes_a_request_once_required_items_are_done(
    firm_id: UUID, staff_id: UUID, client_id: UUID
) -> None:
    request_id = make_request(
        firm_id, client_id, staff_id, status="sent", next_reminder_at=datetime.now(UTC)
    )
    make_request_item(firm_id, request_id, 0, status="accepted")
    make_request_item(firm_id, request_id, 1, status="missing", required=False)

    with tenant_session(firm_id) as db:
        request = db.get_one(DocumentRequest, request_id)
        assert recompute_status(db, request) == "complete"

    with tenant_session(firm_id) as db:
        stored = db.get_one(DocumentRequest, request_id)
        assert (stored.status, stored.next_reminder_at) == ("complete", None)
        assert stored.completed_at is not None


def test_an_empty_patch_changes_nothing(
    staff: TestClient, firm_id: UUID, draft_request: UUID
) -> None:
    with tenant_session(firm_id) as db:
        before = db.scalar(
            select(DocumentRequest.updated_at).where(DocumentRequest.id == draft_request)
        )

    response = staff.patch(f"{REQUESTS}/{draft_request}", json={})

    assert response.status_code == 200
    assert datetime.fromisoformat(response.json()["request"]["updated_at"]) == before


def test_a_cancelled_request_drops_out_of_the_active_count(
    staff: TestClient, firm_id: UUID, staff_id: UUID, client_id: UUID
) -> None:
    request_id = make_request(firm_id, client_id, staff_id, status="sent")

    staff.post(f"{REQUESTS}/{request_id}/cancel")

    assert staff.get("/api/v1/auth/me").json()["usage"]["active_clients"] == 0


def test_request_items_take_every_template_item_field() -> None:
    from app.modules.requests.models import RequestItem  # noqa: PLC0415 - test-local
    from app.modules.templates.schemas import TemplateItemIn  # noqa: PLC0415

    assert set(TemplateItemIn.model_fields) <= set(RequestItem.__table__.columns.keys())


# --- abuse caps and member checks (security review) -------------------------------------------


def _hit_daily_limit(
    staff: TestClient,
    firm_id: UUID,
    client_id: UUID,
    monkeypatch: pytest.MonkeyPatch,
    *,
    demo: bool,
) -> None:
    from app.modules.requests import service  # noqa: PLC0415

    with tenant_session(firm_id) as db:
        firm = db.get_one(Firm, firm_id)
        firm.is_demo = demo
        firm.demo_expires_at = datetime.now(UTC) + timedelta(hours=24) if demo else None
    created_by = make_staff(firm_id, "staff")
    monkeypatch.setattr(service, "DEMO_DAILY_REQUEST_LIMIT" if demo else "DAILY_REQUEST_LIMIT", 2)
    make_request(firm_id, client_id, created_by, status="cancelled")  # cancelled still counts
    make_request(firm_id, client_id, created_by, created_at=datetime.now(UTC) - timedelta(days=2))

    allowed = staff.post(REQUESTS, json=_body(client_id))
    refused = staff.post(REQUESTS, json=_body(client_id))

    assert allowed.status_code == 201
    assert (refused.status_code, refused.json()["code"]) == (429, "rate_limited")
    assert refused.headers["Retry-After"] == "3600"


def test_a_firm_can_create_only_so_many_requests_a_day(
    staff: TestClient, firm_id: UUID, client_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    _hit_daily_limit(staff, firm_id, client_id, monkeypatch, demo=False)


def test_a_demo_firm_has_a_lower_daily_request_limit(
    staff: TestClient, firm_id: UUID, client_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    _hit_daily_limit(staff, firm_id, client_id, monkeypatch, demo=True)


def test_a_removed_member_cannot_create_a_request(firm_id: UUID, client_id: UUID) -> None:
    from app.core.errors import ForbiddenError  # noqa: PLC0415
    from app.modules.auth.sessions import StaffContext  # noqa: PLC0415 - test-local
    from app.modules.requests import service  # noqa: PLC0415
    from app.modules.requests.schemas import RequestCreate  # noqa: PLC0415

    gone = StaffContext(
        session_id=uuid4(), user_id=uuid4(), firm_id=firm_id, role="staff", mfa_verified=True
    )

    with pytest.raises(ForbiddenError):
        service.create_request(gone, RequestCreate.model_validate(_body(client_id)))
