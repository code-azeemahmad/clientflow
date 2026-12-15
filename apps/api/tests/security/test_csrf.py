"""Every state-changing route refuses a request without the double-submit token.

The routes come from the app itself, so a new one is checked without being listed here. No
database or Valkey: the check runs before anything else does.
"""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.security.routes import api_routes

NON_GET_ROUTES = [(method, path) for method, path in api_routes(create_app()) if method != "GET"]


def test_there_are_routes_to_check() -> None:
    assert ("POST", "/api/v1/auth/login") in NON_GET_ROUTES


@pytest.mark.parametrize(("method", "path"), NON_GET_ROUTES)
@pytest.mark.parametrize(
    ("cookie", "header"),
    [(None, None), ("a" * 43, None), (None, "a" * 43), ("a" * 43, "b" * 43), ("", "")],
)
def test_route_needs_a_matching_csrf_header(
    method: str, path: str, cookie: str | None, header: str | None
) -> None:
    browser = TestClient(create_app(), base_url="https://testserver")
    if cookie is not None:
        browser.cookies.set("cf_csrf", cookie)
    headers = {} if header is None else {"X-CSRF-Token": header}

    # The body is invalid on purpose: the CSRF check answers before validation does.
    response = browser.request(method, path, json={}, headers=headers)

    assert (response.status_code, response.json()["code"]) == (403, "csrf_failed")
