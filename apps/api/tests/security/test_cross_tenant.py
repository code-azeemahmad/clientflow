"""Cross-tenant matrix (docs/security.md §4, docs/testing.md "Tenant isolation").

Firm B's owner calls every route that takes an id, with firm A's ids, and a valid body (an
invalid one would stop at 422 before the lookup). Each call must answer exactly as for an id
that exists nowhere (404, same code and detail), and leave firm A untouched.

Firm B signs in as owner, so the owner-only routes are covered too. Every later phase adds its
staff and owner routes with a path id to `ID_ROUTES`: the completeness test fails until it does.
Public token routes (the client portal) are out of scope here. Ids carried in a body or a query
are listed from the OpenAPI schema in `BODY_AND_QUERY_IDS`, each with its own test.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Connection, func, select

from app.core.config import get_settings
from app.core.db import system_session, tenant_session
from app.core.security import hash_token, new_field_encryption_key, new_token
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import AuthToken
from app.modules.clients.models import Client
from app.modules.firms.models import Membership
from app.modules.notifications.models import Notification
from app.modules.outbox.models import OutboxMessage
from app.modules.portal.models import PortalLink, PortalSession
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.templates.models import ChecklistTemplate, TemplateItem
from app.modules.uploads.models import Upload
from tests.factories import (
    make_client,
    make_firm,
    make_portal_link,
    make_portal_session,
    make_request,
    make_request_item,
    make_staff,
    make_staff_session,
    make_template,
    make_template_item,
    make_upload,
)
from tests.security.routes import api_routes
from tests.security.test_authz_matrix import ACCESS, OWNER, STAFF
from tests.support import csrf_browser

API = "/api/v1"


@dataclass(frozen=True)
class Firm:
    """One firm's resources, every kind a route can name."""

    id: UUID
    owner_id: UUID
    member_id: UUID
    client_id: UUID
    template_id: UUID
    request_id: UUID
    item_id: UUID
    other_item_id: UUID
    upload_id: UUID
    notification_id: UUID
    invite_id: UUID
    email_id: UUID


def _seed_firm() -> Firm:
    firm_id = make_firm()
    owner_id = make_staff(firm_id, "owner")
    member_id = make_staff(firm_id, "staff")
    client_id = make_client(firm_id)
    template_id = make_template(firm_id)
    make_template_item(firm_id, template_id)
    request_id = make_request(
        firm_id,
        client_id,
        owner_id,
        status="in_progress",
        due_date=date(2026, 4, 14),
        assigned_user_id=member_id,
    )  # past due: the dashboard test counts it overdue
    item_id = make_request_item(firm_id, request_id, 0)
    other_item_id = make_request_item(firm_id, request_id, 1)  # the last item has its own 409
    upload_id = make_upload(firm_id, request_id, item_id, status="clean")  # staff file actions
    make_portal_link(firm_id, request_id)  # a rotate or cancel would revoke it
    notification_id = uuid4()
    with tenant_session(firm_id) as db:
        db.add(
            Notification(
                id=notification_id,
                firm_id=firm_id,
                user_id=owner_id,
                kind="upload_received",
                title="A file arrived",
            )
        )
    email_id = uuid4()
    with tenant_session(firm_id) as db:
        db.add(
            OutboxMessage(
                id=email_id,
                firm_id=firm_id,
                request_id=request_id,
                client_id=client_id,
                to_email="jane@client.test",
                kind="request_complete",
                template_name="request_complete",
                idempotency_key=f"request_complete:{email_id}",
                subject="All done",
                status="sent",
            )
        )
    invite_id = uuid4()
    with system_session() as db:
        db.add(
            AuthToken(
                id=invite_id,
                purpose="invite",
                firm_id=firm_id,
                email=f"invitee-{invite_id.hex[:8]}@example.com",
                role="staff",
                invited_by=owner_id,
                token_hash=hash_token(uuid4().hex),
                expires_at=datetime.now(UTC) + timedelta(days=7),
            )
        )
    return Firm(
        firm_id,
        owner_id,
        member_id,
        client_id,
        template_id,
        request_id,
        item_id,
        other_item_id,
        upload_id,
        notification_id,
        invite_id,
        email_id,
    )


Params = Callable[[Firm], dict[str, UUID]]

# (method, path) -> (path parameters from the target firm, a body that would succeed there)
ID_ROUTES: dict[tuple[str, str], tuple[Params, dict[str, Any] | None]] = {
    ("DELETE", "/api/v1/firm/invites/{invite_id}"): (lambda f: {"invite_id": f.invite_id}, None),
    ("DELETE", "/api/v1/firm/members/{user_id}"): (lambda f: {"user_id": f.member_id}, None),
    ("GET", "/api/v1/clients/{client_id}"): (lambda f: {"client_id": f.client_id}, None),
    ("PATCH", "/api/v1/clients/{client_id}"): (
        lambda f: {"client_id": f.client_id},
        {"notes": "Changed by another practice"},
    ),
    ("POST", "/api/v1/clients/{client_id}/archive"): (
        lambda f: {"client_id": f.client_id},
        {"cancel_open_requests": True},
    ),
    ("GET", "/api/v1/requests/{request_id}"): (lambda f: {"request_id": f.request_id}, None),
    ("PATCH", "/api/v1/requests/{request_id}"): (
        lambda f: {"request_id": f.request_id},
        {"title": "Changed by another practice"},
    ),
    ("POST", "/api/v1/requests/{request_id}/cancel"): (
        lambda f: {"request_id": f.request_id},
        None,
    ),
    ("POST", "/api/v1/requests/{request_id}/send"): (
        lambda f: {"request_id": f.request_id},
        None,
    ),
    ("POST", "/api/v1/requests/{request_id}/portal-link"): (
        lambda f: {"request_id": f.request_id},
        None,
    ),
    ("POST", "/api/v1/requests/{request_id}/remind"): (
        lambda f: {"request_id": f.request_id},
        None,
    ),
    ("POST", "/api/v1/uploads/{upload_id}/revalidate"): (
        lambda f: {"upload_id": f.upload_id},
        None,
    ),
    ("GET", "/api/v1/outbox/{message_id}/preview"): (lambda f: {"message_id": f.email_id}, None),
    ("POST", "/api/v1/requests/{request_id}/stop-recurrence"): (
        lambda f: {"request_id": f.request_id},
        None,
    ),
    ("POST", "/api/v1/requests/{request_id}/preview-portal"): (
        lambda f: {"request_id": f.request_id},
        None,
    ),
    ("POST", "/api/v1/requests/{request_id}/items"): (
        lambda f: {"request_id": f.request_id},
        {"title": "Extra document"},
    ),
    ("PATCH", "/api/v1/requests/{request_id}/items/{item_id}"): (
        lambda f: {"request_id": f.request_id, "item_id": f.item_id},
        {"status": "not_applicable"},
    ),
    ("DELETE", "/api/v1/requests/{request_id}/items/{item_id}"): (
        lambda f: {"request_id": f.request_id, "item_id": f.item_id},
        None,
    ),
    ("GET", "/api/v1/templates/{template_id}"): (lambda f: {"template_id": f.template_id}, None),
    ("GET", "/api/v1/uploads/{upload_id}/download-url"): (
        lambda f: {"upload_id": f.upload_id},
        None,
    ),
    ("GET", "/api/v1/uploads/{upload_id}/preview-url"): (
        lambda f: {"upload_id": f.upload_id},
        None,
    ),
    ("PATCH", "/api/v1/uploads/{upload_id}"): (
        lambda f: {"upload_id": f.upload_id},
        # Any well-formed item: the upload is not found first. Naming another firm's item is
        # `a_staff_move_cannot_target_another_firms_item`.
        {"item_id": str(uuid4())},
    ),
    ("DELETE", "/api/v1/uploads/{upload_id}"): (lambda f: {"upload_id": f.upload_id}, None),
    ("PUT", "/api/v1/templates/{template_id}"): (
        lambda f: {"template_id": f.template_id},
        {"name": "Changed by another practice", "items": [{"title": "Anything"}]},
    ),
    ("DELETE", "/api/v1/templates/{template_id}"): (
        lambda f: {"template_id": f.template_id},
        None,
    ),
}


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    monkeypatch.setenv("FIELD_ENCRYPTION_KEY", new_field_encryption_key())
    get_settings.cache_clear()
    return create_app()


@pytest.fixture
def victim(db: Connection) -> Firm:
    return _seed_firm()


@pytest.fixture
def attacker(db: Connection) -> Firm:
    return _seed_firm()


def _signed_in(app: FastAPI, firm: Firm) -> TestClient:
    """The firm's owner, signed in with MFA."""
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm.id, firm.owner_id, token_hash=hash_token(token), mfa_verified=True)
    browser = csrf_browser(app)
    browser.cookies.set("cf_session", token)
    return browser


@pytest.fixture
def intruder(app: FastAPI, attacker: Firm) -> TestClient:
    """Firm B's owner (owner, so owner-only routes pass the role gate)."""
    return _signed_in(app, attacker)


def _call(
    browser: TestClient,
    route: tuple[str, str],
    params: dict[str, UUID],
    body: dict[str, Any] | None,
) -> tuple[int, dict[str, Any]]:
    method, path = route
    response = browser.request(method, path.format(**params), json=body)
    answer = response.json() if response.content else {}
    answer.pop("request_id", None)  # differs on every call
    return response.status_code, answer


TENANT_MODELS = (
    Client,
    ChecklistTemplate,
    TemplateItem,
    DocumentRequest,
    RequestItem,
    Membership,
    PortalLink,
    PortalSession,
    Upload,
    Notification,
)


def _snapshot(firm: Firm) -> tuple[object, ...]:
    """Every column of every row a route could change in `firm`, plus its audit count."""
    with tenant_session(firm.id) as db:
        tables = tuple(
            db.execute(
                select(*model.__table__.columns)
                .where(model.firm_id == firm.id)
                .order_by(*model.__table__.primary_key.columns)
            ).all()
            for model in TENANT_MODELS
        )
        audit = db.execute(
            select(func.count()).select_from(AuditEvent).where(AuditEvent.firm_id == firm.id)
        ).scalar_one()
    with system_session() as db:
        invites = db.execute(
            select(*AuthToken.__table__.columns)
            .where(AuthToken.firm_id == firm.id, AuthToken.purpose == "invite")
            .order_by(AuthToken.id)
        ).all()
    return (*tables, audit, invites)


def test_every_route_with_an_id_is_in_the_matrix() -> None:
    firm_scoped = {route for route, kind in ACCESS.items() if kind in {STAFF, OWNER}}
    with_ids = {
        route for route in api_routes(create_app()) if "{" in route[1] and route in firm_scoped
    }

    assert with_ids == set(ID_ROUTES)


@pytest.mark.parametrize("route", sorted(ID_ROUTES), ids=" ".join)
def test_another_firms_id_answers_as_a_missing_one(
    intruder: TestClient, victim: Firm, route: tuple[str, str]
) -> None:
    params, body = ID_ROUTES[route]
    nowhere = {name: uuid4() for name in params(victim)}  # same names, unknown ids
    before = _snapshot(victim)

    foreign = _call(intruder, route, params(victim), body)
    missing = _call(intruder, route, nowhere, body)

    assert foreign[0] == 404
    assert foreign[1]["code"] == "not_found"
    assert foreign == missing  # nothing tells "exists elsewhere" from "exists nowhere"
    assert _snapshot(victim) == before


ITEM_ROUTES = [
    ("PATCH", "/api/v1/requests/{request_id}/items/{item_id}"),
    ("DELETE", "/api/v1/requests/{request_id}/items/{item_id}"),
]


@pytest.mark.parametrize("route", ITEM_ROUTES, ids=" ".join)
@pytest.mark.parametrize("own_request", [True, False], ids=["own request", "own item"])
def test_mixing_own_and_foreign_ids_is_not_found(
    intruder: TestClient, victim: Firm, attacker: Firm, route: tuple[str, str], own_request: bool
) -> None:
    if own_request:  # the intruder's request, the victim's item
        mixed = {"request_id": attacker.request_id, "item_id": victim.item_id}
        nowhere = {"request_id": attacker.request_id, "item_id": uuid4()}
    else:  # the victim's request, the intruder's item
        mixed = {"request_id": victim.request_id, "item_id": attacker.item_id}
        nowhere = {"request_id": uuid4(), "item_id": attacker.item_id}
    _, body = ID_ROUTES[route]
    before = (_snapshot(victim), _snapshot(attacker))

    foreign = _call(intruder, route, mixed, body)
    missing = _call(intruder, route, nowhere, body)

    assert (foreign[0], foreign[1]["code"]) == (404, "not_found")
    assert foreign == missing
    assert (_snapshot(victim), _snapshot(attacker)) == before


# Ids carried in a body or a query string (not in the path): each has its own test below.
# (method, path, field) -> the test that covers it.
BODY_AND_QUERY_IDS = {
    (
        "POST",
        "/api/v1/requests",
        "client_id",
    ): "a_request_cannot_be_created_for_another_firms_client",
    ("POST", "/api/v1/requests", "template_id"): "a_request_cannot_copy_another_firms_template",
    ("POST", "/api/v1/requests", "assigned_user_id"): "another_firms_member_cannot_be_assigned",
    ("PATCH", "/api/v1/requests/{request_id}", "assigned_user_id"): (
        "another_firms_member_cannot_be_assigned"
    ),
    ("GET", "/api/v1/requests", "client_id"): "filtering_by_another_firms_ids_finds_nothing",
    ("GET", "/api/v1/requests", "assigned_to"): "filtering_by_another_firms_ids_finds_nothing",
    (
        "POST",
        "/api/v1/portal/uploads",
        "item_id",
    ): "a_portal_upload_cannot_target_another_firms_item",
    ("PATCH", "/api/v1/uploads/{upload_id}", "item_id"): (
        "a_staff_move_cannot_target_another_firms_item"
    ),
    ("POST", "/api/v1/notifications/read", "ids.*"): (
        "another_firms_notifications_cannot_be_marked_read"
    ),
}


def _uuid_fields(schema: dict[str, Any], name: str, components: dict[str, Any]) -> set[str]:
    """Dotted names of every `format: uuid` field in an OpenAPI schema (`*` for array items)."""
    if "$ref" in schema:
        return _uuid_fields(components[schema["$ref"].rsplit("/", 1)[-1]], name, components)
    found = {name} if schema.get("format") == "uuid" else set()
    for option in schema.get("anyOf", []) + schema.get("oneOf", []) + schema.get("allOf", []):
        found |= _uuid_fields(option, name, components)
    for field, sub in schema.get("properties", {}).items():
        found |= _uuid_fields(sub, f"{name}.{field}" if name else field, components)
    if "items" in schema:
        found |= _uuid_fields(schema["items"], f"{name}.*", components)
    return found


def test_every_id_in_a_body_or_query_has_a_test(app: FastAPI) -> None:
    spec = app.openapi()
    components = spec.get("components", {}).get("schemas", {})
    found = set()
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            fields = set()
            for parameter in operation.get("parameters", []):
                if parameter["in"] != "path":
                    fields |= _uuid_fields(parameter["schema"], parameter["name"], components)
            body = operation.get("requestBody", {}).get("content", {}).get("application/json")
            if body:
                fields |= _uuid_fields(body["schema"], "", components)
            found |= {(method.upper(), path, field) for field in fields}

    assert found == set(BODY_AND_QUERY_IDS)
    assert all(callable(globals().get(f"test_{name}")) for name in BODY_AND_QUERY_IDS.values())


def _create_body(client_id: UUID, **extra: object) -> dict[str, Any]:
    return {
        "client_id": str(client_id),
        "title": "Year end",
        "due_date": (datetime.now(UTC).date() + timedelta(days=30)).isoformat(),
        **extra,
    }


def _answer(response: Response) -> tuple[int, dict[str, Any]]:
    answer = response.json()
    answer.pop("request_id", None)
    return response.status_code, answer


def test_a_request_cannot_be_created_for_another_firms_client(
    intruder: TestClient, victim: Firm, attacker: Firm
) -> None:
    items = [{"title": "Receipts"}]
    before = (_snapshot(victim), _snapshot(attacker))

    foreign = intruder.post(f"{API}/requests", json=_create_body(victim.client_id, items=items))
    missing = intruder.post(f"{API}/requests", json=_create_body(uuid4(), items=items))

    assert (foreign.status_code, foreign.json()["code"]) == (404, "not_found")
    assert _answer(foreign) == _answer(missing)
    assert (_snapshot(victim), _snapshot(attacker)) == before


def test_a_request_cannot_copy_another_firms_template(
    intruder: TestClient, victim: Firm, attacker: Firm
) -> None:
    before = (_snapshot(victim), _snapshot(attacker))

    foreign = intruder.post(
        f"{API}/requests",
        json=_create_body(attacker.client_id, template_id=str(victim.template_id)),
    )
    missing = intruder.post(
        f"{API}/requests", json=_create_body(attacker.client_id, template_id=str(uuid4()))
    )

    assert (foreign.status_code, foreign.json()["code"]) == (404, "not_found")
    assert _answer(foreign) == _answer(missing)
    assert (_snapshot(victim), _snapshot(attacker)) == before


@pytest.mark.parametrize("on_create", [True, False], ids=["create", "edit"])
def test_another_firms_member_cannot_be_assigned(
    intruder: TestClient, victim: Firm, attacker: Firm, on_create: bool
) -> None:
    def assign(user_id: UUID) -> Response:
        if on_create:
            body = _create_body(
                attacker.client_id, items=[{"title": "Receipts"}], assigned_user_id=str(user_id)
            )
            return intruder.post(f"{API}/requests", json=body)
        return intruder.patch(
            f"{API}/requests/{attacker.request_id}", json={"assigned_user_id": str(user_id)}
        )

    before = (_snapshot(victim), _snapshot(attacker))

    foreign = assign(victim.member_id)
    missing = assign(uuid4())

    assert foreign.status_code == 422
    assert _answer(foreign) == _answer(missing)
    assert (_snapshot(victim), _snapshot(attacker)) == before


@pytest.mark.parametrize(
    ("field", "victim_id"),
    [
        ("client_id", lambda f: f.client_id),
        ("assigned_to", lambda f: f.member_id),  # the victim's request is assigned to them
    ],
)
def test_filtering_by_another_firms_ids_finds_nothing(
    intruder: TestClient, victim: Firm, field: str, victim_id: Callable[[Firm], UUID]
) -> None:
    response = intruder.get(f"{API}/requests", params={field: str(victim_id(victim))})

    assert response.status_code == 200
    assert response.json()["items"] == []


def _portal_client(app: FastAPI, firm: Firm) -> TestClient:
    """A client of `firm`, signed in to the portal of one of its sent requests."""
    request_id = make_request(
        firm.id, firm.client_id, firm.owner_id, status="sent", sent_at=datetime.now(UTC)
    )
    raw, token_hash = new_token()
    link_id = make_portal_link(firm.id, request_id)
    make_portal_session(firm.id, request_id, link_id=link_id, token_hash=token_hash)
    client = csrf_browser(app)
    client.cookies.set("cf_portal", raw)
    return client


def test_a_portal_upload_cannot_target_another_firms_item(
    app: FastAPI, victim: Firm, attacker: Firm
) -> None:
    """A client of firm B, signed in to its own sent request, names firm A's item."""
    client = _portal_client(app, attacker)
    body = {"filename": "a.pdf", "content_type": "application/pdf", "size_bytes": 100}
    before = _snapshot(victim)

    foreign = client.post(f"{API}/portal/uploads", json=body | {"item_id": str(victim.item_id)})
    missing = client.post(f"{API}/portal/uploads", json=body | {"item_id": str(uuid4())})

    assert (foreign.status_code, foreign.json()["code"]) == (404, "not_found")
    assert _answer(foreign) == _answer(missing)
    assert _snapshot(victim) == before
    with tenant_session(attacker.id) as db:
        assert db.scalars(select(Upload.id)).all() == [attacker.upload_id]  # nothing new


def test_another_firms_notifications_cannot_be_marked_read(
    intruder: TestClient, victim: Firm
) -> None:
    before = _snapshot(victim)
    path = f"{API}/notifications/read"

    foreign = intruder.post(path, json={"ids": [str(victim.notification_id)]})
    missing = intruder.post(path, json={"ids": [str(uuid4())]})
    everything = intruder.post(path, json={"all": True})

    # Ignored, not refused: the answer is the same for an id that exists nowhere.
    assert (foreign.status_code, foreign.content) == (missing.status_code, missing.content)
    assert (foreign.status_code, everything.status_code) == (204, 204)
    assert _snapshot(victim) == before


def test_a_staff_move_cannot_target_another_firms_item(
    intruder: TestClient, victim: Firm, attacker: Firm
) -> None:
    """Firm B moves its own file and names firm A's item."""
    before = (_snapshot(victim), _snapshot(attacker))
    path = f"{API}/uploads/{attacker.upload_id}"

    foreign = intruder.patch(path, json={"item_id": str(victim.other_item_id)})
    missing = intruder.patch(path, json={"item_id": str(uuid4())})

    assert (foreign.status_code, foreign.json()["code"]) == (404, "not_found")
    assert _answer(foreign) == _answer(missing)
    assert (_snapshot(victim), _snapshot(attacker)) == before


@pytest.mark.parametrize(
    "route",
    [
        ("POST", "/portal/uploads/{upload_id}/complete", None),
        ("DELETE", "/portal/uploads/{upload_id}", None),
        ("POST", "/portal/items/{item_id}/not-applicable", {"note": "Not ours"}),
    ],
    ids=lambda route: f"{route[0]} {route[1]}",
)
def test_portal_routes_answer_another_firms_ids_as_missing(
    app: FastAPI, victim: Firm, attacker: Firm, route: tuple[str, str, dict[str, Any] | None]
) -> None:
    """Portal routes are out of `ID_ROUTES` (token, not staff, auth): the same check here."""
    method, path, body = route
    victim_request = make_request(
        victim.id, victim.client_id, victim.owner_id, status="sent", sent_at=datetime.now(UTC)
    )
    victim_item = make_request_item(victim.id, victim_request, 0)
    upload_id = make_upload(
        victim.id,
        victim_request,
        victim_item,
        link_id=make_portal_link(victim.id, victim_request),
    )
    client = _portal_client(app, attacker)
    before = _snapshot(victim)

    foreign = client.request(
        method, API + path.format(upload_id=upload_id, item_id=victim_item), json=body
    )
    missing = client.request(
        method, API + path.format(upload_id=uuid4(), item_id=uuid4()), json=body
    )

    assert (foreign.status_code, foreign.json()["code"]) == (404, "not_found")
    assert _answer(foreign) == _answer(missing)
    assert _snapshot(victim) == before


@pytest.mark.parametrize(
    ("path", "foreign_ids"),
    [
        ("/clients", lambda f: {str(f.client_id)}),
        ("/templates", lambda f: {str(f.template_id)}),
        ("/requests", lambda f: {str(f.request_id)}),
        ("/firm/members", lambda f: {str(f.owner_id), str(f.member_id)}),
        ("/firm/invites", lambda f: {str(f.invite_id)}),
        ("/notifications", lambda f: {str(f.notification_id)}),
    ],
)
def test_lists_show_only_the_callers_firm(
    intruder: TestClient,
    victim: Firm,
    path: str,
    foreign_ids: Callable[[Firm], set[str]],
) -> None:
    response = intruder.get(f"{API}{path}")

    assert response.status_code == 200
    assert foreign_ids(victim).isdisjoint(_all_ids(response.json()))


def _all_ids(value: object) -> set[str]:
    """Every UUID-looking string anywhere in a JSON body."""
    if isinstance(value, dict):
        return {found for item in value.values() for found in _all_ids(item)}
    if isinstance(value, list):
        return {found for item in value for found in _all_ids(item)}
    if isinstance(value, str):
        try:
            return {str(UUID(value))}
        except ValueError:
            return set()
    return set()


def test_the_dashboard_counts_only_the_callers_firm(
    app: FastAPI, intruder: TestClient, victim: Firm
) -> None:
    # Work only the victim has: another overdue request, items to review, items done.
    extra = make_request(victim.id, victim.client_id, victim.owner_id, status="sent")
    make_request_item(victim.id, extra, 0, status="received")
    make_request_item(victim.id, extra, 1, status="na_proposed")
    make_request_item(victim.id, extra, 2, status="accepted")
    owner = _signed_in(app, victim)
    victims_view = owner.get(f"{API}/dashboard/summary")  # fills the victim's cache entry first

    response = intruder.get(f"{API}/dashboard/summary")

    # The intruder's firm: one in-progress request, past due, with two missing items.
    assert response.status_code == 200
    assert response.json() == {
        "open": 1,
        "overdue": 1,
        "due_7d": 0,
        "awaiting_review": 0,
        "completion_pct": 0,
    }
    assert victims_view.json()["awaiting_review"] == 2  # the victim's work was there to leak
