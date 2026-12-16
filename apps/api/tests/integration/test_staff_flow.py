"""P3 exit criterion (docs/roadmap.md): a new practice can create a client, create a request
from one of its checklist templates and see it on the dashboard.

One path through the real app, with nothing seeded by hand: sign-up provisions the firm and its
templates, the verification link comes from the (fake) email, MFA uses a real TOTP code.
"""

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pyotp
import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Connection

from app.core.config import get_settings
from app.core.cookies import CSRF, cookie_name
from app.core.security import new_field_encryption_key
from app.integrations.email.base import EmailMessage
from app.integrations.email.fake import FakeEmailSender
from app.main import create_app
from app.modules.auth import emails as auth_emails
from app.workers.celery_app import celery_app
from tests.support import csrf_browser

API = "/api/v1"
PASSWORD = "correct horse battery staple"  # noqa: S105  # test value
EMAIL = "owner@example.com"
TEMPLATE = "UK MTD quarterly"
LONDON = ZoneInfo("Europe/London")  # the firm's time zone: due dates are checked in it


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> list[EmailMessage]:
    """Runs email tasks in-process and collects what would have been sent."""
    sender = FakeEmailSender()
    monkeypatch.setattr(auth_emails, "get_email_sender", lambda: sender)
    monkeypatch.setitem(celery_app.conf, "task_always_eager", True)
    monkeypatch.setitem(celery_app.conf, "task_eager_propagates", True)
    return sender.sent


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    monkeypatch.setenv("FIELD_ENCRYPTION_KEY", new_field_encryption_key())
    get_settings.cache_clear()
    return create_app()


def _ok(response: Response, status: int = 200) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body: dict[str, Any] = response.json() if response.content else {}
    return body


def _signed_up_owner(app: FastAPI, outbox: list[EmailMessage]) -> TestClient:
    """Sign up, verify the email from its link, sign in and enrol MFA: a fully signed-in owner."""
    browser = csrf_browser(app)
    signup = {
        "firm_name": "Flow & Co Accountants",
        "full_name": "Fran Flow",
        "email": EMAIL,
        "password": PASSWORD,
        "country": "GB",
        "timezone": "Europe/London",
    }
    _ok(browser.post(f"{API}/auth/signup", json=signup), 202)
    token = re.search(r"/verify-email\?token=([A-Za-z0-9_-]{43})", outbox[-1].text)
    assert token is not None
    _ok(
        browser.post(f"{API}/auth/verify-email", json={"token": token[1], "password": PASSWORD}),
        204,
    )

    _ok(browser.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD}))
    browser.headers["X-CSRF-Token"] = browser.cookies[cookie_name(CSRF)]
    secret = re.search(
        r"secret=([A-Z2-7]{32})", _ok(browser.post(f"{API}/auth/mfa/enroll"))["otpauth_uri"]
    )
    assert secret is not None
    _ok(browser.post(f"{API}/auth/mfa/verify", json={"code": pyotp.TOTP(secret[1]).now()}))
    browser.headers["X-CSRF-Token"] = browser.cookies[cookie_name(CSRF)]  # rotated on MFA success
    return browser


def test_a_new_practice_creates_a_client_and_a_request_from_a_template_and_sees_it(
    app: FastAPI, outbox: list[EmailMessage]
) -> None:
    staff = _signed_up_owner(app, outbox)
    empty = _ok(staff.get(f"{API}/dashboard/summary"))

    templates = _ok(staff.get(f"{API}/templates"))["items"]
    template_id = next(t["id"] for t in templates if t["name"] == TEMPLATE)
    template = _ok(staff.get(f"{API}/templates/{template_id}"))
    client = _ok(
        staff.post(
            f"{API}/clients", json={"display_name": "Acme Ltd", "email": "books@acme.example"}
        ),
        201,
    )
    client_id = client["id"]
    due = (datetime.now(UTC).astimezone(LONDON).date() + timedelta(days=30)).isoformat()
    created = _ok(
        staff.post(
            f"{API}/requests",
            json={
                "client_id": client_id,
                "template_id": template_id,
                "title": "Q1 bookkeeping",
                "due_date": due,
            },
        ),
        201,
    )
    request_id = created["request"]["id"]

    # The request carries its own copy of the template's checklist, in order.
    detail = _ok(staff.get(f"{API}/requests/{request_id}"))
    assert detail["request"]["status"] == "draft"
    assert [i["title"] for i in detail["items"]] == [i["title"] for i in template["items"]]
    assert {i["status"] for i in detail["items"]} == {"missing"}

    # The dashboard and the client's workspace show it.
    summary = _ok(staff.get(f"{API}/dashboard/summary"))
    assert (empty["open"], summary["open"]) == (0, 1)
    workspace = _ok(staff.get(f"{API}/clients/{client_id}"))
    assert [(r["id"], r["status"]) for r in workspace["requests"]] == [(request_id, "draft")]
    assert workspace["requests"][0]["progress"] == {"done": 0, "total": len(template["items"])}
