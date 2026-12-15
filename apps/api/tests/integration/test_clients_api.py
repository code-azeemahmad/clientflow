"""Clients API (T3.3, docs/api.md "Clients"): real database (app role, RLS) and Valkey."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Connection, select

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.security import hash_token
from app.main import create_app
from app.modules.clients.models import Client
from app.modules.requests.models import DocumentRequest, RequestSeries
from tests.factories import (
    make_client,
    make_firm,
    make_request,
    make_request_item,
    make_series,
    make_staff,
    make_staff_session,
)
from tests.support import csrf_browser

CLIENTS = "/api/v1/clients"
ALICE = {"display_name": "Alice Archer", "email": "alice@example.com"}


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    get_settings.cache_clear()
    return create_app()


@pytest.fixture
def firm_id(db: Connection) -> UUID:
    return make_firm(name="Smith & Co")


@pytest.fixture
def staff_id(firm_id: UUID) -> UUID:
    return make_staff(firm_id, "staff")


@pytest.fixture
def staff(app: FastAPI, firm_id: UUID, staff_id: UUID) -> TestClient:
    return _signed_in(app, firm_id, staff_id)


def _signed_in(app: FastAPI, firm_id: UUID, user_id: UUID) -> TestClient:
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, user_id, token_hash=hash_token(token), mfa_verified=True)
    browser = csrf_browser(app)
    browser.cookies.set("cf_session", token)
    return browser


def _other_firm(app: FastAPI) -> tuple[UUID, TestClient]:
    firm = make_firm(name="Other Practice")
    return firm, _signed_in(app, firm, make_staff(firm))


def _field_errors(response: Response) -> set[tuple[str, str]]:
    assert response.status_code == 422, response.text
    return {(error["field"], error["code"]) for error in response.json()["errors"]}


def _names(response: Response) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["display_name"] for item in response.json()["items"]]


def _request(firm_id: UUID, client_id: UUID, user_id: UUID, **values: Any) -> UUID:
    return make_request(firm_id, client_id, created_by=user_id, **values)


def _request_row(firm_id: UUID, request_id: UUID) -> DocumentRequest:
    with tenant_session(firm_id) as db:
        row = db.execute(select(DocumentRequest).where(DocumentRequest.id == request_id))
        return row.scalar_one()


# --- create -----------------------------------------------------------------------------------


def test_create_returns_the_new_client(staff: TestClient) -> None:
    body = ALICE | {
        "secondary_names": ["Archer Bakery Ltd"],
        "phone": "+44 20 7946 0000",
        "external_ref": "AC-104",
        "notes": "Prefers email.\nYear end: March.",
    }

    response = staff.post(CLIENTS, json=body)

    assert response.status_code == 201
    client = response.json()
    assert {key: client[key] for key in body} == body
    assert (client["email_status"], client["archived_at"]) == ("ok", None)
    UUID(client["id"])


def test_create_normalises_whitespace_in_names(staff: TestClient) -> None:
    response = staff.post(CLIENTS, json=ALICE | {"display_name": "  Alice   Archer "})

    assert response.json()["display_name"] == "Alice Archer"


def test_a_live_client_email_can_be_used_once_per_firm(app: FastAPI, staff: TestClient) -> None:
    staff.post(CLIENTS, json=ALICE)
    _, other_firm = _other_firm(app)

    duplicate = staff.post(CLIENTS, json=ALICE | {"email": "ALICE@example.com"})
    elsewhere = other_firm.post(CLIENTS, json=ALICE)

    assert (duplicate.status_code, duplicate.json()["code"]) == (409, "client_email_taken")
    assert elsewhere.status_code == 201


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"display_name": ""}, ("display_name", "too_short")),
        ({"display_name": "x" * 201}, ("display_name", "too_long")),
        ({"display_name": "Visit evil.example now"}, ("display_name", "value_error")),
        ({"display_name": "Alice\u202eArcher"}, ("display_name", "value_error")),
        ({"email": "not-an-email"}, ("email", "value_error")),
        ({"secondary_names": ["A"] * 11}, ("secondary_names", "too_long")),
        ({"phone": "call me"}, ("phone", "string_pattern_mismatch")),
        ({"external_ref": "x" * 101}, ("external_ref", "too_long")),
        ({"notes": "x" * 2001}, ("notes", "too_long")),
        ({"role": "vip"}, ("role", "extra_forbidden")),
    ],
)
def test_create_validates_every_field(
    staff: TestClient, change: dict[str, Any], error: tuple[str, str]
) -> None:
    response = staff.post(CLIENTS, json=ALICE | change)

    assert error in _field_errors(response)


# --- list -------------------------------------------------------------------------------------


def test_list_is_ordered_by_name_and_paged_by_cursor(staff: TestClient, firm_id: UUID) -> None:
    for name in ("Eve", "Bob", "Dan", "Alice", "Carol"):
        make_client(firm_id, display_name=name)

    seen: list[str] = []
    cursor: str | None = None
    for _ in range(3):
        params: dict[str, Any] = {"limit": 2} | ({"cursor": cursor} if cursor else {})
        page = staff.get(CLIENTS, params=params)
        seen += _names(page)
        cursor = page.json()["next_cursor"]

    assert seen == ["Alice", "Bob", "Carol", "Dan", "Eve"]
    assert cursor is None


def test_list_pages_through_clients_with_the_same_name(staff: TestClient, firm_id: UUID) -> None:
    twins = {make_client(firm_id, display_name="Sam Lee") for _ in range(3)}

    first = staff.get(CLIENTS, params={"limit": 2}).json()
    second = staff.get(CLIENTS, params={"limit": 2, "cursor": first["next_cursor"]}).json()

    ids = {item["id"] for item in first["items"] + second["items"]}
    assert ids == {str(twin) for twin in twins}
    assert second["next_cursor"] is None


def test_search_matches_part_of_the_name_or_email(staff: TestClient, firm_id: UUID) -> None:
    make_client(firm_id, display_name="Margaret Thornton", email="mt@example.com")
    make_client(firm_id, display_name="Oliver Bennett", email="books@thornton-farm.example")
    make_client(firm_id, display_name="Zoe Ward", email="zoe@example.com")

    found = staff.get(CLIENTS, params={"q": "thornton"})

    assert _names(found) == ["Margaret Thornton", "Oliver Bennett"]


def test_search_treats_like_wildcards_literally(staff: TestClient, firm_id: UUID) -> None:
    make_client(firm_id, display_name="100% Organic Ltd")
    make_client(firm_id, display_name="1000 Widgets")

    assert _names(staff.get(CLIENTS, params={"q": "100%"})) == ["100% Organic Ltd"]
    assert _names(staff.get(CLIENTS, params={"q": "_"})) == []


def test_list_shows_live_or_archived_clients(staff: TestClient, firm_id: UUID) -> None:
    make_client(firm_id, display_name="Live")
    make_client(firm_id, display_name="Gone", archived_at=datetime.now(UTC))

    assert _names(staff.get(CLIENTS)) == ["Live"]
    assert _names(staff.get(CLIENTS, params={"archived": "true"})) == ["Gone"]


def test_list_counts_open_requests(staff: TestClient, firm_id: UUID, staff_id: UUID) -> None:
    client = make_client(firm_id, display_name="Busy")
    for status in ("draft", "sent", "in_progress", "complete", "cancelled"):
        _request(firm_id, client, staff_id, status=status)

    item = staff.get(CLIENTS).json()["items"][0]

    assert (item["display_name"], item["open_requests"]) == ("Busy", 3)


def test_list_is_never_cached_and_hides_other_firms(app: FastAPI, staff: TestClient) -> None:
    other, _ = _other_firm(app)
    make_client(other, display_name="Not Yours")

    response = staff.get(CLIENTS)

    assert response.headers["Cache-Control"] == "no-store"
    assert _names(response) == []


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({"cursor": "not-a-cursor"}, "cursor"),
        ({"cursor": "WyJhIiwibm90LWEtdXVpZCJd"}, "cursor"),  # ["a","not-a-uuid"]
        ({"limit": 0}, "limit"),
        ({"limit": 101}, "limit"),
        ({"q": "x" * 101}, "q"),
        ({"sort": "email"}, "sort"),
        ({"q": "a\x00b"}, "q"),
        ({"cursor": "WyJcdTAwMDAiLCJ4Il0"}, "cursor"),  # ["\u0000","x"]
        ({"cursor": "WyJcdWQ4MDAiLCJ4Il0"}, "cursor"),  # ["\ud800","x"]
    ],
)
def test_list_validates_its_query(staff: TestClient, params: dict[str, Any], field: str) -> None:
    errors = _field_errors(staff.get(CLIENTS, params=params))

    assert field in {name for name, _ in errors}


# --- workspace --------------------------------------------------------------------------------


def test_workspace_lists_requests_newest_first_with_progress(
    staff: TestClient, firm_id: UUID, staff_id: UUID
) -> None:
    client = make_client(firm_id, **ALICE)
    today = datetime.now(ZoneInfo("Europe/London")).date()
    older = _request(firm_id, client, staff_id, title="Q4", status="sent",
                     due_date=today - timedelta(days=1))  # fmt: skip
    newer = _request(firm_id, client, staff_id, title="Q1", status="draft",
                     due_date=today - timedelta(days=1))  # fmt: skip
    with tenant_session(firm_id) as db:
        db.execute(
            DocumentRequest.__table__.update()
            .where(DocumentRequest.id == older)
            .values(created_at=datetime.now(UTC) - timedelta(days=90))
        )
    for position, status in enumerate(("accepted", "not_applicable", "missing", "rejected")):
        make_request_item(firm_id, older, position=position, status=status)

    response = staff.get(f"{CLIENTS}/{client}")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert body["client"]["email"] == ALICE["email"]
    assert [(r["id"], r["progress"], r["overdue"]) for r in body["requests"]] == [
        (str(newer), {"done": 0, "total": 0}, False),  # a draft is never overdue
        (str(older), {"done": 2, "total": 4}, True),
    ]


def test_overdue_uses_the_firms_time_zone(app: FastAPI) -> None:
    """ "Today" is the firm's date: a due date of yesterday in Auckland is overdue, today's not."""
    firm = make_firm(timezone="Pacific/Auckland")
    user = make_staff(firm)
    client = make_client(firm)
    auckland_today = datetime.now(ZoneInfo("Pacific/Auckland")).date()
    _request(firm, client, user, status="sent", due_date=auckland_today - timedelta(days=1))
    _request(firm, client, user, status="sent", due_date=auckland_today, title="Due today")

    body = _signed_in(app, firm, user).get(f"{CLIENTS}/{client}").json()

    assert {r["title"]: r["overdue"] for r in body["requests"]} == {
        "Q1 bookkeeping": True,
        "Due today": False,
    }


# --- update -----------------------------------------------------------------------------------


def test_update_changes_only_the_fields_sent(staff: TestClient, firm_id: UUID) -> None:
    client = make_client(firm_id, **ALICE, phone="0123 456", notes="Keep")

    response = staff.patch(
        f"{CLIENTS}/{client}", json={"display_name": "Alice Baker", "phone": None}
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["display_name"], body["email"]) == ("Alice Baker", ALICE["email"])
    assert (body["phone"], body["notes"]) == (None, "Keep")
    assert body["updated_at"] >= body["created_at"]


@pytest.mark.parametrize("field", ["display_name", "email", "secondary_names"])
def test_update_refuses_null_for_a_required_field(
    staff: TestClient, firm_id: UUID, db: Connection, field: str
) -> None:
    client = make_client(firm_id, **ALICE, notes="Keep")

    response = staff.patch(f"{CLIENTS}/{client}", json={"notes": "Changed", field: None})

    assert response.status_code == 422
    assert "not_nullable" in {code for _, code in _field_errors(response)}
    with tenant_session(firm_id) as session:
        row = session.execute(select(Client.display_name, Client.notes).where(Client.id == client))
        assert tuple(row.one()) == (ALICE["display_name"], "Keep")  # nothing changed


def test_blank_notes_are_stored_as_null(staff: TestClient, firm_id: UUID) -> None:
    created = staff.post(CLIENTS, json={**ALICE, "notes": "  \n "}).json()
    updated = staff.patch(f"{CLIENTS}/{created['id']}", json={"notes": ""}).json()

    assert (created["notes"], updated["notes"]) == (None, None)


def test_list_rejects_a_bad_cursor(staff: TestClient) -> None:
    response = staff.get(CLIENTS, params={"cursor": "not-a-cursor"})

    assert response.status_code == 422
    assert _field_errors(response) == {("cursor", "invalid_cursor")}


def test_update_refuses_an_email_another_live_client_uses(staff: TestClient, firm_id: UUID) -> None:
    make_client(firm_id, **ALICE)
    bob = make_client(firm_id, display_name="Bob", email="bob@example.com")

    response = staff.patch(f"{CLIENTS}/{bob}", json={"email": "Alice@Example.com"})

    assert (response.status_code, response.json()["code"]) == (409, "client_email_taken")


def test_an_archived_client_cannot_be_changed(staff: TestClient, firm_id: UUID) -> None:
    client = make_client(firm_id, archived_at=datetime.now(UTC))

    response = staff.patch(f"{CLIENTS}/{client}", json={"notes": "x"})

    assert (response.status_code, response.json()["code"]) == (409, "client_archived")


# --- archive ----------------------------------------------------------------------------------


def test_archive_frees_the_email_address(staff: TestClient, firm_id: UUID) -> None:
    client = make_client(firm_id, **ALICE)

    archived = staff.post(f"{CLIENTS}/{client}/archive", json={})
    again = staff.post(CLIENTS, json=ALICE)

    assert archived.status_code == 200
    assert archived.json()["archived_at"] is not None
    assert again.status_code == 201


def test_archive_refuses_a_client_with_open_requests(
    staff: TestClient, firm_id: UUID, staff_id: UUID
) -> None:
    client = make_client(firm_id)
    request = _request(firm_id, client, staff_id, status="sent")

    response = staff.post(f"{CLIENTS}/{client}/archive", json={"cancel_open_requests": False})

    assert (response.status_code, response.json()["code"]) == (409, "client_has_open_requests")
    assert _names(staff.get(CLIENTS)) == ["Sam Client"]
    assert _request_row(firm_id, request).status == "sent"


def test_archive_can_cancel_open_requests(staff: TestClient, firm_id: UUID, staff_id: UUID) -> None:
    client = make_client(firm_id)
    reminder = datetime.now(UTC) + timedelta(days=1)
    open_ids = [
        _request(firm_id, client, staff_id, status=status, next_reminder_at=reminder)
        for status in ("draft", "sent", "in_progress")
    ]
    complete = _request(firm_id, client, staff_id, status="complete")

    response = staff.post(f"{CLIENTS}/{client}/archive", json={"cancel_open_requests": True})

    assert response.status_code == 200
    cancelled = [_request_row(firm_id, request_id) for request_id in open_ids]
    assert {(r.status, r.next_reminder_at) for r in cancelled} == {("cancelled", None)}
    assert all(r.cancelled_at is not None for r in cancelled)
    assert _request_row(firm_id, complete).status == "complete"


def test_archive_stops_the_clients_recurring_series(staff: TestClient, firm_id: UUID) -> None:
    client = make_client(firm_id)
    series = make_series(firm_id, client)

    response = staff.post(f"{CLIENTS}/{client}/archive")

    assert response.status_code == 200
    with tenant_session(firm_id) as db:
        assert db.scalar(select(RequestSeries.active).where(RequestSeries.id == series)) is False


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [("POST", "", ALICE), ("PATCH", "/{id}", {"notes": "x"}), ("POST", "/{id}/archive", None)],
)
def test_every_client_response_is_never_cached(
    staff: TestClient, firm_id: UUID, method: str, path: str, body: Any
) -> None:
    client = make_client(firm_id, display_name="Bob", email="bob@example.com")

    response = staff.request(method, CLIENTS + path.format(id=client), json=body)

    assert response.status_code < 300
    assert response.headers["Cache-Control"] == "no-store"


def test_archive_needs_no_body(staff: TestClient, firm_id: UUID) -> None:
    client = make_client(firm_id, **ALICE)

    response = staff.post(f"{CLIENTS}/{client}/archive")

    assert response.status_code == 200
    assert response.json()["archived_at"] is not None


def test_archive_with_cancel_and_no_open_requests_just_archives(
    staff: TestClient, firm_id: UUID
) -> None:
    client = make_client(firm_id, **ALICE)

    response = staff.post(f"{CLIENTS}/{client}/archive", json={"cancel_open_requests": True})

    assert response.status_code == 200
    assert response.json()["archived_at"] is not None


def test_archiving_an_archived_client_changes_nothing(staff: TestClient, firm_id: UUID) -> None:
    archived_at = datetime(2026, 1, 5, 9, 30, tzinfo=UTC)
    client = make_client(firm_id, archived_at=archived_at)

    response = staff.post(f"{CLIENTS}/{client}/archive", json={})

    assert response.status_code == 200
    assert datetime.fromisoformat(response.json()["archived_at"]) == archived_at


# --- another firm's client: 404 everywhere ------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "suffix", "body"),
    [
        ("GET", "", None),
        ("PATCH", "", {"notes": "x"}),
        ("POST", "/archive", {"cancel_open_requests": True}),
    ],
)
def test_another_firms_client_is_not_found(
    app: FastAPI, staff: TestClient, method: str, suffix: str, body: dict[str, Any] | None
) -> None:
    other_firm, _ = _other_firm(app)
    foreign = make_client(other_firm)

    for client_id in (foreign, uuid4()):
        response = staff.request(method, f"{CLIENTS}/{client_id}{suffix}", json=body)
        assert (response.status_code, response.json()["code"]) == (404, "not_found")

    with tenant_session(other_firm) as db:
        row = db.execute(select(Client.archived_at, Client.notes).where(Client.id == foreign))
        assert tuple(row.one()) == (None, None)  # neither archived nor edited


def test_due_dates_are_plain_dates(staff: TestClient, firm_id: UUID, staff_id: UUID) -> None:
    client = make_client(firm_id)
    _request(firm_id, client, staff_id, due_date=date(2026, 4, 14))

    body = staff.get(f"{CLIENTS}/{client}").json()

    assert body["requests"][0]["due_date"] == "2026-04-14"
