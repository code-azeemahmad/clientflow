"""Abuse caps, write limits, body size and audit entries added after the P3 reviews
(owner 2026-12-15): real database, Valkey and app."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, select

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.middleware import MAX_BODY_BYTES
from app.core.security import hash_token
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.firms.models import Firm
from tests.factories import (
    make_client,
    make_firm,
    make_request,
    make_request_item,
    make_staff,
    make_staff_session,
    make_template,
)
from tests.support import csrf_browser

API = "/api/v1"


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


@pytest.fixture
def staff(app: FastAPI, firm_id: UUID, staff_id: UUID) -> TestClient:
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, staff_id, token_hash=hash_token(token), mfa_verified=True)
    browser = csrf_browser(app)
    browser.cookies.set("cf_session", token)
    return browser


def _make_demo(firm_id: UUID) -> None:
    with tenant_session(firm_id) as db:
        firm = db.get_one(Firm, firm_id)
        firm.is_demo = True
        firm.demo_expires_at = datetime.now(UTC) + timedelta(hours=24)


def _audit(firm_id: UUID) -> list[tuple[str, dict[str, Any]]]:
    with tenant_session(firm_id) as db:
        rows = db.execute(
            select(AuditEvent.action, AuditEvent.metadata_).order_by(AuditEvent.id)
        ).all()
    return [(row.action, row.metadata_) for row in rows]


# --- body size --------------------------------------------------------------------------------


def test_a_body_over_64_kb_is_refused_before_parsing(staff: TestClient) -> None:
    body = b'{"display_name":"' + b"x" * MAX_BODY_BYTES + b'"}'

    response = staff.post(
        f"{API}/clients", content=body, headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 413
    assert response.json()["code"] == "body_too_large"
    assert response.headers["X-Request-ID"]


def test_a_chunked_body_over_64_kb_is_refused(staff: TestClient) -> None:
    def chunks() -> Any:
        for _ in range(5):
            yield b"x" * (MAX_BODY_BYTES // 4)

    response = staff.post(
        f"{API}/clients", content=chunks(), headers={"Content-Type": "application/json"}
    )

    assert (response.status_code, response.json()["code"]) == (413, "body_too_large")


def test_the_largest_valid_template_fits_even_in_accented_text(staff: TestClient) -> None:
    long = "é" * 1000
    body = {
        "name": "Ü" * 120,
        "description": long,
        "items": [{"title": f"{i:02d} " + "é" * 197, "help_text": long} for i in range(50)],
    }

    response = staff.post(f"{API}/templates", json=body)

    assert response.status_code == 201, response.text


def test_client_writes_share_a_per_firm_rate(staff: TestClient, firm_id: UUID) -> None:
    client = make_client(firm_id)

    statuses = [
        staff.patch(f"{API}/clients/{client}", json={"notes": str(n)}).status_code
        for n in range(61)
    ]

    assert statuses[:60] == [200] * 60
    assert statuses[60] == 429


def test_a_body_under_the_limit_still_works(staff: TestClient) -> None:
    response = staff.post(
        f"{API}/clients",
        json={"display_name": "Alice", "email": "a@example.com", "notes": "x" * 2000},
    )

    assert response.status_code == 201


# --- caps -------------------------------------------------------------------------------------


@pytest.mark.parametrize("demo", [False, True])
def test_a_firm_has_a_client_cap_archived_included(
    staff: TestClient, firm_id: UUID, monkeypatch: pytest.MonkeyPatch, demo: bool
) -> None:
    from app.modules.clients import service  # noqa: PLC0415 - test-local

    if demo:
        _make_demo(firm_id)
    monkeypatch.setattr(service, "DEMO_MAX_CLIENTS" if demo else "MAX_CLIENTS", 2)
    make_client(firm_id)
    make_client(firm_id, archived_at=datetime.now(UTC))

    response = staff.post(f"{API}/clients", json={"display_name": "C", "email": "c@example.com"})

    assert (response.status_code, response.json()["code"]) == (409, "client_limit_reached")


def test_a_demo_firm_has_a_lower_template_cap(
    staff: TestClient, firm_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.templates import service  # noqa: PLC0415 - test-local

    _make_demo(firm_id)
    monkeypatch.setattr(service, "DEMO_MAX_TEMPLATES", 1)
    make_template(firm_id)

    response = staff.post(
        f"{API}/templates", json={"name": "Mine", "items": [{"title": "Receipts"}]}
    )

    assert (response.status_code, response.json()["code"]) == (409, "template_limit_reached")


def test_template_writes_share_a_per_firm_rate(
    app: FastAPI, staff: TestClient, firm_id: UUID
) -> None:
    template = make_template(firm_id)
    colleague = make_staff(firm_id, "staff")
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, colleague, token_hash=hash_token(token), mfa_verified=True)
    other_session = csrf_browser(app)
    other_session.cookies.set("cf_session", token)

    statuses = [staff.delete(f"{API}/templates/{template}").status_code for _ in range(60)]
    refused = other_session.delete(f"{API}/templates/{template}")

    assert set(statuses) == {204}
    assert (refused.status_code, refused.json()["code"]) == (429, "rate_limited")


def test_item_routes_count_against_the_item_write_rate(app: FastAPI) -> None:
    from fastapi.routing import APIRoute, iter_route_contexts  # noqa: PLC0415 - test-local

    contexts = [
        context
        for context in iter_route_contexts(app.routes)
        if isinstance(context.original_route, APIRoute)
        and context.path.startswith(f"{API}/requests/{{request_id}}/items")
    ]
    limited = [
        context.path
        for context in contexts
        if any(
            dependency.call.__name__ == "firm_write_limit_items_write"
            for dependency in context.original_route.dependant.dependencies
        )
    ]

    assert len(contexts) == len(limited) == 3


# --- audit ------------------------------------------------------------------------------------


def test_a_client_email_change_is_audited_but_not_a_case_change(
    staff: TestClient, firm_id: UUID
) -> None:
    client = make_client(firm_id, email="alice@example.com")

    staff.patch(f"{API}/clients/{client}", json={"email": "Alice@Example.com"})
    staff.patch(f"{API}/clients/{client}", json={"email": "alice@new.example"})

    assert _audit(firm_id) == [
        ("client.email_changed", {"from": "Alice@Example.com", "to": "alice@new.example"})
    ]


def test_archiving_a_client_is_audited_with_the_requests_it_cancelled(
    staff: TestClient, firm_id: UUID, staff_id: UUID
) -> None:
    client = make_client(firm_id)
    open_request = make_request(firm_id, client, staff_id, status="sent")

    staff.post(f"{API}/clients/{client}/archive", json={"cancel_open_requests": True})
    staff.post(f"{API}/clients/{client}/archive")  # again: nothing new

    details = {"cancelled_request_ids": [str(open_request)], "stopped_series_ids": []}
    assert _audit(firm_id) == [("client.archived", details)]


def test_item_not_applicable_note_change_and_removal_are_audited(
    staff: TestClient, firm_id: UUID, staff_id: UUID
) -> None:
    request_id = make_request(firm_id, make_client(firm_id), staff_id, status="sent")
    item = make_request_item(firm_id, request_id, 0)
    other = make_request_item(firm_id, request_id, 1)
    path = f"{API}/requests/{request_id}/items"

    staff.patch(f"{path}/{item}", json={"status": "not_applicable", "status_note": "Closed."})
    staff.patch(f"{path}/{item}", json={"status": "not_applicable", "status_note": "Closed."})
    staff.patch(f"{path}/{item}", json={"status": "not_applicable", "status_note": "Sold."})
    staff.delete(f"{path}/{other}")

    request = {"request_id": str(request_id)}
    assert _audit(firm_id) == [
        ("item.not_applicable", request | {"from": "missing"}),
        ("item.note_changed", request | {"status": "not_applicable"}),
        ("item.removed", request | {"status": "missing"}),
    ]
