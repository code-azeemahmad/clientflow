"""Dashboard summary (docs/api.md "Dashboard", FR-REQ-10): real database (app role, RLS) and
Valkey."""

import time
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, insert

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.security import hash_token
from app.main import create_app
from app.modules.clients.models import Client
from app.modules.dashboard import service
from app.modules.dashboard.cache import SUMMARY_KEY, invalidate_summary
from app.modules.firms.service import firm_today
from app.modules.requests.models import DocumentRequest, RequestItem
from tests.factories import (
    make_client,
    make_firm,
    make_request,
    make_request_item,
    make_staff,
    make_staff_session,
)
from tests.support import csrf_browser

API = "/api/v1"
SUMMARY = f"{API}/dashboard/summary"
EMPTY = {"open": 0, "overdue": 0, "due_7d": 0, "awaiting_review": 0, "completion_pct": None}


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    get_settings.cache_clear()
    return create_app()


@pytest.fixture
def firm_id(db: Connection) -> UUID:
    return make_firm()


@pytest.fixture
def staff_id(firm_id: UUID) -> UUID:
    return make_staff(firm_id, "staff")


def _browser(app: FastAPI, firm_id: UUID, user_id: UUID) -> TestClient:
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, user_id, token_hash=hash_token(token), mfa_verified=True)
    browser = csrf_browser(app)
    browser.cookies.set("cf_session", token)
    return browser


@pytest.fixture
def staff(app: FastAPI, firm_id: UUID, staff_id: UUID) -> TestClient:
    return _browser(app, firm_id, staff_id)


def _firm_today(firm_id: UUID) -> date:
    with tenant_session(firm_id) as db:
        return firm_today(db, firm_id)


@pytest.fixture
def today(firm_id: UUID) -> date:
    return _firm_today(firm_id)


@pytest.fixture
def new_request(firm_id: UUID, staff_id: UUID, today: date) -> Callable[..., UUID]:
    def make(status: str = "sent", due_in: int = 14, items: tuple[str, ...] = ()) -> UUID:
        request_id = make_request(
            firm_id,
            make_client(firm_id),
            staff_id,
            status=status,
            due_date=today + timedelta(days=due_in),
        )
        for position, item_status in enumerate(items):
            make_request_item(firm_id, request_id, position, status=item_status)
        return request_id

    return make


def _key(firm_id: UUID) -> str:
    return f"cache:firm:{firm_id}:{SUMMARY_KEY}"


def _summary(staff: TestClient) -> dict[str, Any]:
    response = staff.get(SUMMARY)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def test_an_empty_firm_has_zero_counts_and_no_completion(staff: TestClient) -> None:
    response = staff.get(SUMMARY)

    assert response.status_code == 200
    assert response.json() == EMPTY
    assert response.headers["cache-control"] == "no-store"


def test_signed_out_callers_are_refused(app: FastAPI) -> None:
    response = csrf_browser(app).get(SUMMARY)

    assert response.status_code == 401


def test_counts_follow_the_request_and_item_rules(
    staff: TestClient, new_request: Callable[..., UUID]
) -> None:
    new_request("draft", due_in=-3, items=("missing",))  # open; never overdue nor counted
    new_request("sent", due_in=-1, items=("received", "accepted", "missing"))  # overdue
    new_request("in_progress", due_in=0, items=("na_proposed", "not_applicable"))  # due today
    new_request("sent", due_in=7, items=("rejected",))  # last day of "due in 7 days"
    new_request("sent", due_in=8)  # too late for due_7d
    new_request("complete", due_in=-5, items=("received", "accepted"))  # closed: not counted
    new_request("cancelled", due_in=2, items=("received",))  # closed: not counted

    summary = _summary(staff)

    # items of sent/in-progress requests: received, accepted, missing, na_proposed, N/A, rejected
    assert summary == {
        "open": 5,
        "overdue": 1,
        "due_7d": 2,
        "awaiting_review": 2,  # received + na_proposed
        "completion_pct": 33,  # 2 done of 6
    }


@pytest.mark.parametrize(
    ("items", "expected"),
    [
        (("accepted", "accepted", "missing"), 66),  # rounded down: 100 only when all done
        (("accepted", "not_applicable"), 100),
        (("missing",), 0),
    ],
)
def test_completion_is_a_whole_percent_rounded_down(
    staff: TestClient, new_request: Callable[..., UUID], items: tuple[str, ...], expected: int
) -> None:
    new_request("in_progress", items=items)

    assert _summary(staff)["completion_pct"] == expected


def test_another_firms_requests_are_not_counted(
    app: FastAPI, staff: TestClient, new_request: Callable[..., UUID]
) -> None:
    new_request("sent", due_in=-1, items=("received",))
    other = make_firm()
    other_staff = _browser(app, other, make_staff(other, "owner"))

    mine = _summary(staff)
    theirs = _summary(other_staff)

    assert mine["open"] == 1
    assert theirs == EMPTY


def test_the_summary_is_cached_per_firm(
    staff: TestClient, firm_id: UUID, new_request: Callable[..., UUID], valkey_client: redis.Redis
) -> None:
    assert _summary(staff) == EMPTY
    new_request("sent")  # written behind the API's back: nothing invalidates

    cached = _summary(staff)

    assert cached == EMPTY
    ttl = valkey_client.ttl(_key(firm_id))
    assert 0 < int(str(ttl)) <= 30


def test_the_summary_still_works_without_valkey(
    staff: TestClient, new_request: Callable[..., UUID], request: pytest.FixtureRequest
) -> None:
    new_request("sent")
    request.getfixturevalue("unreachable_valkey")  # after sign-in: the cache fails open

    assert _summary(staff)["open"] == 1


def _create(staff: TestClient, firm_id: UUID, _request: UUID) -> None:
    today = _firm_today(firm_id)
    body = {
        "client_id": str(make_client(firm_id)),
        "title": "Year end",
        "due_date": (today + timedelta(days=30)).isoformat(),
        "items": [{"title": "Receipts"}],
    }
    assert staff.post(f"{API}/requests", json=body).status_code == 201


def _edit(staff: TestClient, firm_id: UUID, request: UUID) -> None:
    due = (_firm_today(firm_id) + timedelta(days=60)).isoformat()
    assert staff.patch(f"{API}/requests/{request}", json={"due_date": due}).status_code == 200


def _cancel(staff: TestClient, _firm_id: UUID, request: UUID) -> None:
    assert staff.post(f"{API}/requests/{request}/cancel").status_code == 200


def _add_item(staff: TestClient, _firm_id: UUID, request: UUID) -> None:
    response = staff.post(f"{API}/requests/{request}/items", json={"title": "Payslips"})
    assert response.status_code == 201, response.text


def _review_item(staff: TestClient, firm_id: UUID, request: UUID) -> None:
    item = make_request_item(firm_id, request, 5, status="received")
    staff.get(SUMMARY)  # cache the summary with the new item in it
    response = staff.patch(f"{API}/requests/{request}/items/{item}", json={"status": "accepted"})
    assert response.status_code == 200, response.text


def _remove_item(staff: TestClient, firm_id: UUID, request: UUID) -> None:
    item = make_request_item(firm_id, request, 5)
    staff.get(SUMMARY)
    assert staff.delete(f"{API}/requests/{request}/items/{item}").status_code == 204


def _archive_client(staff: TestClient, firm_id: UUID, request: UUID) -> None:
    with tenant_session(firm_id) as db:
        client_id = db.get_one(DocumentRequest, request).client_id
    response = staff.post(f"{API}/clients/{client_id}/archive", json={"cancel_open_requests": True})
    assert response.status_code == 200, response.text


@pytest.mark.parametrize(
    "write",
    [_create, _edit, _cancel, _add_item, _review_item, _remove_item, _archive_client],
    ids=lambda write: write.__name__.lstrip("_"),
)
def test_request_and_item_writes_refresh_the_summary(
    staff: TestClient,
    firm_id: UUID,
    new_request: Callable[..., UUID],
    write: Callable[[TestClient, UUID, UUID], None],
    valkey_client: redis.Redis,
) -> None:
    request = new_request("in_progress", due_in=3, items=("missing",))
    _summary(staff)  # cached; the write helpers that add rows behind the API cache again

    write(staff, firm_id, request)

    assert valkey_client.exists(_key(firm_id)) == 0
    with tenant_session(firm_id) as db:
        expected = service._summary(db, firm_id, firm_today(db, firm_id)).model_dump(mode="json")
    assert _summary(staff) == expected


def test_a_refused_write_keeps_the_cached_summary(
    staff: TestClient, firm_id: UUID, new_request: Callable[..., UUID], valkey_client: redis.Redis
) -> None:
    request = new_request("complete")
    _summary(staff)

    response = staff.post(f"{API}/requests/{request}/cancel")

    assert response.status_code == 409
    assert valkey_client.exists(_key(firm_id)) == 1  # a rolled-back write changes nothing


def test_a_firm_time_zone_change_refreshes_the_summary(
    app: FastAPI, staff: TestClient, firm_id: UUID, valkey_client: redis.Redis
) -> None:
    owner = _browser(app, firm_id, make_staff(firm_id, "owner"))
    _summary(staff)

    response = owner.patch(f"{API}/firm", json={"timezone": "Pacific/Auckland"})

    assert response.status_code == 200, response.text
    assert valkey_client.exists(_key(firm_id)) == 0


def test_a_cached_entry_of_another_shape_is_replaced(
    staff: TestClient, firm_id: UUID, new_request: Callable[..., UUID], valkey_client: redis.Redis
) -> None:
    new_request("sent")
    valkey_client.set(_key(firm_id), '{"open": 9, "renamed": 1}', ex=30)

    summary = _summary(staff)

    assert summary["open"] == 1
    assert valkey_client.exists(_key(firm_id)) == 0


def test_a_session_before_mfa_is_refused(app: FastAPI, firm_id: UUID, staff_id: UUID) -> None:
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, staff_id, token_hash=hash_token(token), mfa_verified=False)
    browser = csrf_browser(app)
    browser.cookies.set("cf_session", token)

    response = browser.get(SUMMARY)

    assert response.status_code == 401
    assert response.json()["code"] == "mfa_required"


P95_LIMIT_SECONDS = 0.3  # NFR-04
SEEDED_CLIENTS = 300
ITEMS_PER_REQUEST = 10
TIMED_CALLS = 40


def _seed_busy_firm(firm_id: UUID, staff_id: UUID, today: date) -> None:
    statuses = ("missing", "received", "accepted", "rejected", "not_applicable")
    clients = [
        {
            "id": uuid4(),
            "firm_id": firm_id,
            "display_name": f"Client {n:03d}",
            "email": f"client{n}@example.test",
        }
        for n in range(SEEDED_CLIENTS)
    ]
    requests = [
        {
            "id": uuid4(),
            "firm_id": firm_id,
            "client_id": client["id"],
            "created_by": staff_id,
            "title": f"Request {n}",
            "status": ("draft", "sent", "in_progress", "complete")[n % 4],
            "due_date": today + timedelta(days=n % 30 - 10),
        }
        for n, client in enumerate(clients)
        for _ in range(2)
    ]
    items = [
        {
            "firm_id": firm_id,
            "request_id": request["id"],
            "position": position,
            "title": f"Item {position}",
            "status": statuses[position % len(statuses)],
        }
        for request in requests
        for position in range(ITEMS_PER_REQUEST)
    ]
    with tenant_session(firm_id) as db:
        db.execute(insert(Client), clients)
        db.execute(insert(DocumentRequest), requests)
        db.execute(insert(RequestItem), items)


@pytest.mark.slow
def test_uncached_summary_p95_is_under_300ms_with_300_clients(
    staff: TestClient, firm_id: UUID, staff_id: UUID, today: date
) -> None:
    _seed_busy_firm(firm_id, staff_id, today)
    staff.get(SUMMARY)  # warm up the app and the connection pool
    timings = []

    for _ in range(TIMED_CALLS):
        invalidate_summary(firm_id)
        started = time.perf_counter()
        response = staff.get(SUMMARY)
        timings.append(time.perf_counter() - started)
        assert response.status_code == 200

    p95 = sorted(timings)[int(TIMED_CALLS * 0.95) - 1]
    assert p95 < P95_LIMIT_SECONDS, f"p95 {p95 * 1000:.0f} ms"
    assert response.json()["open"] == SEEDED_CLIENTS * 2 * 3 // 4
