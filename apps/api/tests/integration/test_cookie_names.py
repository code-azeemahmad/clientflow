"""Session and CSRF cookie names (docs/security.md §5): `__Host-` prefixed when the app is served
over https, plain over http (local `next dev`). Real database and Valkey."""

from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Connection

from app.core.config import get_settings
from app.core.cookies import cookie_name
from app.core.security import hash_password, hash_token
from app.main import create_app
from tests.factories import make_firm, make_staff, make_staff_session
from tests.support import HTTPS_BASE_URL

API = "/api/v1"
PASSWORD = "correct horse battery staple"  # noqa: S105  # test value
EMAIL = "cookies@example.com"


@pytest.fixture
def http_site(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_BASE_URL", "http://localhost:3000")
    get_settings.cache_clear()


@pytest.fixture
def https_site(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_BASE_URL", "https://app.example.com")
    get_settings.cache_clear()


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    return create_app()


@pytest.fixture
def browser(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, base_url=HTTPS_BASE_URL, client=("203.0.113.9", 50000)) as client:
        yield client


@pytest.fixture
def firm_id(db: Connection) -> UUID:
    return make_firm()


def _set_cookie(response: Response, name: str) -> str:
    """The Set-Cookie header for `name`, lower-cased; fails if there is none."""
    headers = response.headers.get_list("set-cookie")
    return next(header for header in headers if header.startswith(f"{name}=")).lower()


def _session_token(firm_id: UUID) -> str:
    user_id = make_staff(firm_id, "owner")
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, user_id, token_hash=hash_token(token), mfa_verified=True)
    return token


def _with_csrf(browser: TestClient, name: str) -> None:
    token = browser.cookies[name]
    browser.headers["X-CSRF-Token"] = token


@pytest.mark.usefixtures("http_site")
def test_plain_names_over_http() -> None:
    assert (cookie_name("cf_session"), cookie_name("cf_csrf")) == ("cf_session", "cf_csrf")


@pytest.mark.usefixtures("https_site")
def test_host_prefixed_names_over_https() -> None:
    assert cookie_name("cf_session") == "__Host-cf_session"
    assert cookie_name("cf_csrf") == "__Host-cf_csrf"


@pytest.mark.usefixtures("https_site")
def test_over_https_login_sets_host_prefixed_cookies_a_browser_will_accept(
    browser: TestClient, firm_id: UUID
) -> None:
    make_staff(
        firm_id,
        "owner",
        email=EMAIL,
        password_hash=hash_password(PASSWORD),
        email_verified_at=datetime.now(UTC),
    )
    csrf = browser.get(f"{API}/auth/csrf")
    _with_csrf(browser, "__Host-cf_csrf")

    login = browser.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})

    assert login.status_code == 200
    for header in (_set_cookie(csrf, "__Host-cf_csrf"), _set_cookie(login, "__Host-cf_session")):
        # What the prefix requires, or the browser drops the cookie.
        assert "; secure" in header
        assert "; path=/" in header
        assert "domain=" not in header
    assert not [h for h in login.headers.get_list("set-cookie") if h.startswith("cf_")]


@pytest.mark.usefixtures("https_site")
def test_over_https_a_session_works_only_under_the_prefixed_name(
    browser: TestClient, firm_id: UUID
) -> None:
    token = _session_token(firm_id)

    browser.cookies.set("cf_session", token)  # planted from a neighbouring subdomain, say
    plain = browser.get(f"{API}/auth/me")
    browser.cookies.clear()
    browser.cookies.set("__Host-cf_session", token)
    prefixed = browser.get(f"{API}/auth/me")

    assert plain.status_code == 401
    assert prefixed.status_code == 200


@pytest.mark.usefixtures("https_site")
def test_over_https_the_csrf_check_reads_only_the_prefixed_cookie(browser: TestClient) -> None:
    browser.cookies.set("cf_csrf", "planted-token")
    browser.headers["X-CSRF-Token"] = "planted-token"

    response = browser.post(f"{API}/auth/logout")

    assert (response.status_code, response.json()["code"]) == (403, "csrf_failed")


@pytest.mark.parametrize("https", [False, True], ids=["http", "https"])
def test_logout_clears_the_session_and_replaces_the_csrf_token(
    app: FastAPI,
    firm_id: UUID,
    monkeypatch: pytest.MonkeyPatch,
    https: bool,
) -> None:
    site = "https://app.example.com" if https else "http://localhost:3000"
    monkeypatch.setenv("APP_BASE_URL", site)
    get_settings.cache_clear()
    session, csrf = cookie_name("cf_session"), cookie_name("cf_csrf")
    with TestClient(app, base_url=HTTPS_BASE_URL) as browser:
        browser.get(f"{API}/auth/csrf")
        before = browser.cookies[csrf]
        browser.headers["X-CSRF-Token"] = before
        browser.cookies.set(session, _session_token(firm_id))

        response = browser.post(f"{API}/auth/logout")

        assert response.status_code == 204
        assert "max-age=0" in _set_cookie(response, session)
        assert _set_cookie(response, csrf)
        assert browser.cookies[csrf] != before
