"""Who may call each route (docs/api.md §3, docs/security.md §11).

Every route of the app must be listed here: an unlisted one fails the suite, so a new route
cannot ship without someone deciding who may call it.
"""

import re
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from sqlalchemy import Connection

from app.core.config import get_settings
from app.core.security import hash_token, new_field_encryption_key, new_token
from app.main import create_app
from tests.factories import (
    make_client,
    make_firm,
    make_portal_link,
    make_portal_session,
    make_request,
    make_staff,
    make_staff_session,
)
from tests.security.routes import api_routes, other_route_paths
from tests.support import csrf_browser

PUBLIC, PRE_MFA, STAFF, OWNER, CLIENT = "P", "PM", "S", "O", "C"  # C: portal session
ACCESS = {
    ("GET", "/api/v1/healthz"): PUBLIC,
    ("GET", "/api/v1/readyz"): PUBLIC,  # internal only: Nginx denies it (T8)
    ("GET", "/api/v1/metrics"): PUBLIC,  # internal only: Nginx denies it (T8)
    ("GET", "/api/v1/auth/csrf"): PUBLIC,
    ("POST", "/api/v1/auth/signup"): PUBLIC,
    ("POST", "/api/v1/auth/verify-email"): PUBLIC,
    ("POST", "/api/v1/auth/login"): PUBLIC,
    ("POST", "/api/v1/auth/password/forgot"): PUBLIC,
    ("POST", "/api/v1/auth/password/reset"): PUBLIC,
    ("POST", "/api/v1/auth/mfa/enroll"): PRE_MFA,
    ("POST", "/api/v1/auth/mfa/verify"): PRE_MFA,
    ("POST", "/api/v1/auth/mfa/recover"): PRE_MFA,
    ("POST", "/api/v1/auth/logout"): PRE_MFA,
    ("GET", "/api/v1/auth/me"): STAFF,
    ("POST", "/api/v1/auth/invites/accept"): PUBLIC,
    ("GET", "/api/v1/firm"): STAFF,
    ("PATCH", "/api/v1/firm"): OWNER,
    ("GET", "/api/v1/firm/members"): STAFF,
    ("POST", "/api/v1/firm/invites"): OWNER,
    ("GET", "/api/v1/firm/invites"): OWNER,
    ("DELETE", "/api/v1/firm/invites/{invite_id}"): OWNER,
    ("DELETE", "/api/v1/firm/members/{user_id}"): OWNER,
    ("GET", "/api/v1/doc-types"): STAFF,
    ("GET", "/api/v1/dashboard/summary"): STAFF,
    ("GET", "/api/v1/clients"): STAFF,
    ("POST", "/api/v1/clients"): STAFF,
    ("GET", "/api/v1/clients/{client_id}"): STAFF,
    ("PATCH", "/api/v1/clients/{client_id}"): STAFF,
    ("POST", "/api/v1/clients/{client_id}/archive"): STAFF,
    ("GET", "/api/v1/requests"): STAFF,
    ("POST", "/api/v1/requests"): STAFF,
    ("GET", "/api/v1/requests/{request_id}"): STAFF,
    ("PATCH", "/api/v1/requests/{request_id}"): STAFF,
    ("POST", "/api/v1/requests/{request_id}/cancel"): STAFF,
    ("POST", "/api/v1/requests/{request_id}/send"): STAFF,
    ("POST", "/api/v1/requests/{request_id}/portal-link"): STAFF,
    ("GET", "/api/v1/requests/recurring"): STAFF,
    ("POST", "/api/v1/requests/{request_id}/remind"): STAFF,
    ("POST", "/api/v1/requests/{request_id}/stop-recurrence"): STAFF,
    ("POST", "/api/v1/requests/{request_id}/preview-portal"): STAFF,
    ("POST", "/api/v1/requests/{request_id}/items"): STAFF,
    ("PATCH", "/api/v1/requests/{request_id}/items/{item_id}"): STAFF,
    ("DELETE", "/api/v1/requests/{request_id}/items/{item_id}"): STAFF,
    ("POST", "/api/v1/portal/session"): PUBLIC,  # 10/min per IP; exchanges a link token
    ("GET", "/api/v1/portal/request"): CLIENT,
    ("POST", "/api/v1/portal/logout"): CLIENT,
    ("POST", "/api/v1/portal/uploads"): CLIENT,  # 30/h per session; previews get 403
    ("POST", "/api/v1/portal/uploads/{upload_id}/complete"): CLIENT,
    ("DELETE", "/api/v1/portal/uploads/{upload_id}"): CLIENT,
    ("POST", "/api/v1/portal/items/{item_id}/not-applicable"): CLIENT,
    ("GET", "/api/v1/templates"): STAFF,
    ("POST", "/api/v1/templates"): STAFF,
    ("GET", "/api/v1/templates/{template_id}"): STAFF,
    ("PUT", "/api/v1/templates/{template_id}"): STAFF,
    ("DELETE", "/api/v1/templates/{template_id}"): STAFF,
    ("GET", "/api/v1/notifications"): STAFF,
    ("POST", "/api/v1/notifications/read"): STAFF,
    ("GET", "/api/v1/outbox"): STAFF,
    ("GET", "/api/v1/outbox/{message_id}/preview"): STAFF,
    ("GET", "/api/v1/uploads/{upload_id}/download-url"): STAFF,  # 120/min per firm; audited
    ("GET", "/api/v1/uploads/{upload_id}/preview-url"): STAFF,  # shares the download limit
    ("PATCH", "/api/v1/uploads/{upload_id}"): STAFF,
    ("POST", "/api/v1/uploads/{upload_id}/revalidate"): STAFF,  # per-firm and per-file limits
    ("GET", "/api/v1/review-queue"): STAFF,
    ("DELETE", "/api/v1/uploads/{upload_id}"): STAFF,
}


# What a session that has not passed MFA gets from each pre-MFA route with an empty body.
PRE_MFA_ANSWER = {
    "/api/v1/auth/mfa/enroll": 200,
    "/api/v1/auth/mfa/verify": 422,
    "/api/v1/auth/mfa/recover": 422,
    "/api/v1/auth/logout": 204,
}
DOCS_PAGES = {"/api/openapi.json", "/api/docs", "/docs/oauth2-redirect"}  # local/test only


def _routes(access: str) -> list[tuple[str, str]]:
    return [route for route, kind in ACCESS.items() if kind == access]


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    monkeypatch.setenv("FIELD_ENCRYPTION_KEY", new_field_encryption_key())
    get_settings.cache_clear()
    return create_app()


def _session_without_mfa(firm_id: UUID) -> str:
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, make_staff(firm_id), token_hash=hash_token(token))
    return token


def _staff_session(firm_id: UUID, role: str) -> str:
    """A session that has passed MFA, for a member with `role`."""
    token = uuid4().hex + uuid4().hex[:11]
    user_id = make_staff(firm_id, role)
    make_staff_session(firm_id, user_id, token_hash=hash_token(token), mfa_verified=True)
    return token


def _concrete(path: str) -> str:
    """Every `{…}` path parameter filled with a fresh UUID (all path ids are UUIDs), so a call
    reaches the route's checks instead of stopping at a path validation error."""
    return re.sub(r"\{[a-z_]+\}", lambda _: str(uuid4()), path)


def _portal_session(firm_id: UUID) -> str:
    """A live client portal session (raw cookie value) on a sent request."""
    owner = make_staff(firm_id)
    request_id = make_request(firm_id, make_client(firm_id), owner, status="sent")
    raw, token_hash = new_token()
    link_id = make_portal_link(firm_id, request_id)
    make_portal_session(firm_id, request_id, link_id=link_id, token_hash=token_hash)
    return raw


def _call(
    app: FastAPI,
    route: tuple[str, str],
    *,
    token: str | None = None,
    portal_token: str | None = None,
) -> tuple[int, str]:
    method, path = route
    browser = csrf_browser(app)
    if token is not None:
        browser.cookies.set("cf_session", token)
    if portal_token is not None:
        browser.cookies.set("cf_portal", portal_token)
    response = browser.request(method, _concrete(path), json={} if method != "GET" else None)
    is_problem = response.headers.get("content-type") == "application/problem+json"
    return response.status_code, response.json()["code"] if is_problem else ""


def test_every_route_has_a_declared_access_level() -> None:
    assert api_routes(create_app()) == sorted(ACCESS)


def test_every_path_parameter_is_filled() -> None:
    assert not [path for _, path in ACCESS if "{" in _concrete(path)]


def test_nothing_is_served_outside_the_api_routes() -> None:
    """A mount or WebSocket route would not appear in the table above."""
    assert other_route_paths(create_app()) == DOCS_PAGES


@pytest.mark.parametrize("route", _routes(PUBLIC))
def test_public_routes_need_no_session(app: FastAPI, route: tuple[str, str]) -> None:
    status, code = _call(app, route)

    assert status < 500 or route[1] == "/api/v1/readyz"  # no database probe target in tests
    assert status not in (403, 404, 405)
    assert code != "unauthenticated"


@pytest.mark.parametrize(
    "route", _routes(PRE_MFA) + _routes(STAFF) + _routes(OWNER) + _routes(CLIENT)
)
def test_other_routes_refuse_a_visitor(app: FastAPI, route: tuple[str, str]) -> None:
    assert _call(app, route) == (401, "unauthenticated")


@pytest.mark.parametrize("route", _routes(STAFF) + _routes(OWNER))
def test_staff_routes_refuse_a_session_without_mfa(app: FastAPI, route: tuple[str, str]) -> None:
    assert _call(app, route, token=_session_without_mfa(make_firm())) == (401, "mfa_required")


@pytest.mark.parametrize("route", _routes(PRE_MFA))
def test_pre_mfa_routes_accept_a_session_without_mfa(app: FastAPI, route: tuple[str, str]) -> None:
    status, _ = _call(app, route, token=_session_without_mfa(make_firm()))

    assert status == PRE_MFA_ANSWER[route[1]]


@pytest.mark.parametrize("route", _routes(OWNER))
def test_owner_routes_refuse_a_staff_member(app: FastAPI, route: tuple[str, str]) -> None:
    assert _call(app, route, token=_staff_session(make_firm(), "staff")) == (403, "forbidden")


@pytest.mark.parametrize("route", _routes(STAFF) + _routes(OWNER))
def test_staff_and_owner_routes_let_an_owner_past_the_gate(
    app: FastAPI, route: tuple[str, str]
) -> None:
    status, code = _call(app, route, token=_staff_session(make_firm(), "owner"))

    assert status not in (401, 403)
    assert code not in ("unauthenticated", "mfa_required", "forbidden")


@pytest.mark.parametrize("route", _routes(CLIENT))
def test_portal_routes_refuse_a_staff_session(app: FastAPI, route: tuple[str, str]) -> None:
    assert _call(app, route, token=_staff_session(make_firm(), "owner")) == (401, "unauthenticated")


@pytest.mark.parametrize("route", _routes(PRE_MFA) + _routes(STAFF) + _routes(OWNER))
def test_staff_routes_refuse_a_portal_session(app: FastAPI, route: tuple[str, str]) -> None:
    assert _call(app, route, portal_token=_portal_session(make_firm())) == (
        401,
        "unauthenticated",
    )


@pytest.mark.parametrize("route", _routes(CLIENT))
def test_portal_routes_let_a_portal_session_past_the_gate(
    app: FastAPI, route: tuple[str, str]
) -> None:
    status, code = _call(app, route, portal_token=_portal_session(make_firm()))

    assert status not in (401, 403)
    assert code != "unauthenticated"
