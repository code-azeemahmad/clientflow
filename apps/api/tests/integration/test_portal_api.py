"""Client portal sessions and the client's request view (T4.4, docs/api.md "Client portal",
security.md §3): real database (app role, RLS, definer functions)."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, select, update
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.core.db import system_session, tenant_session
from app.core.request_context import RequestMeta
from app.core.security import hash_password, hash_token, new_token
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import RESET_PASSWORD, AuthToken, User
from app.modules.auth.password_reset import reset_password
from app.modules.portal import sessions
from app.modules.portal.models import PortalLink, PortalSession
from app.modules.requests.models import DocumentRequest
from tests.factories import (
    make_client,
    make_firm,
    make_portal_link,
    make_portal_session,
    make_request,
    make_request_item,
    make_staff,
    make_staff_session,
    make_upload,
)
from tests.support import csrf_browser

PORTAL = "/api/v1/portal"


def _today() -> date:
    return datetime.now(UTC).date()


PASSWORD = "correct horse battery staple"  # noqa: S105  # test value


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    get_settings.cache_clear()
    return create_app()


@pytest.fixture
def firm_id(db: Connection) -> UUID:
    return make_firm(name="Archer & Co")


@pytest.fixture
def staff_id(firm_id: UUID) -> UUID:
    return make_staff(firm_id, "staff")


@pytest.fixture
def client_id(firm_id: UUID) -> UUID:
    return make_client(firm_id)


@pytest.fixture
def request_id(firm_id: UUID, client_id: UUID, staff_id: UUID) -> UUID:
    return make_request(
        firm_id,
        client_id,
        staff_id,
        title="Q1 bookkeeping",
        status="sent",
        due_date=_today() + timedelta(days=10),
    )


@pytest.fixture
def link_token(firm_id: UUID, request_id: UUID) -> str:
    raw, token_hash = new_token()
    make_portal_link(firm_id, request_id, token_hash=token_hash)
    return raw


@pytest.fixture
def browser(app: FastAPI) -> TestClient:
    return csrf_browser(app)


def _start(browser: TestClient, token: str) -> Any:
    return browser.post(f"{PORTAL}/session", json={"token": token})


def _portal_client(app: FastAPI, firm_id: UUID, request_id: UUID, **session: Any) -> TestClient:
    """A browser holding a portal session cookie (a link session unless `created_by_staff`)."""
    raw, token_hash = new_token()
    if "created_by_staff" not in session and "link_id" not in session:
        session["link_id"] = make_portal_link(firm_id, request_id)
    make_portal_session(firm_id, request_id, token_hash=token_hash, **session)
    browser = csrf_browser(app)
    browser.cookies.set("cf_portal", raw)
    return browser


def _sessions(firm_id: UUID) -> list[PortalSession]:
    with tenant_session(firm_id) as db:
        return list(db.scalars(select(PortalSession)))


def _link(firm_id: UUID, request_id: UUID) -> PortalLink:
    with tenant_session(firm_id) as db:
        return db.execute(
            select(PortalLink).where(PortalLink.request_id == request_id)
        ).scalar_one()


# --- POST /portal/session -----------------------------------------------------------------------


def test_a_live_link_starts_a_session(
    browser: TestClient, firm_id: UUID, client_id: UUID, request_id: UUID, link_token: str
) -> None:
    response = _start(browser, link_token)

    assert response.status_code == 200
    assert response.json() == {"firm_name": "Archer & Co", "request_title": "Q1 bookkeeping"}
    assert response.headers["cache-control"] == "no-store"
    cookie = response.headers["set-cookie"]
    for attribute in ("cf_portal=", "HttpOnly", "Max-Age=43200", "Path=/", "SameSite=lax"):
        assert attribute in cookie
    (session,) = _sessions(firm_id)
    assert session.token_hash == hash_token(response.cookies["cf_portal"])
    assert (session.request_id, session.created_by_staff) == (request_id, None)
    assert session.link_id == _link(firm_id, request_id).id
    assert session.expires_at - session.created_at == timedelta(hours=2)
    link = _link(firm_id, request_id)
    assert (link.use_count, link.last_used_at is not None) == (1, True)
    with tenant_session(firm_id) as db:
        event = db.execute(select(AuditEvent)).scalar_one()
    assert (event.action, event.actor_kind, event.actor_id) == (
        "portal.session_started",
        "client",
        client_id,
    )


def _unusable_links(firm_id: UUID, client_id: UUID, staff_id: UUID) -> dict[str, str]:
    """name -> raw token of a link that must not open a portal."""

    def link(status: str = "sent", client: UUID = client_id, **values: Any) -> str:
        request = make_request(
            firm_id, client, staff_id, status=status, due_date=_today() + timedelta(days=5)
        )
        raw, token_hash = new_token()
        make_portal_link(firm_id, request, token_hash=token_hash, **values)
        return raw

    archived = make_client(firm_id, archived_at=datetime.now(UTC))
    return {
        "unknown": new_token()[0],
        "malformed": "not a token",
        "too short": new_token()[0][:20],
        "revoked": link(revoked_at=datetime.now(UTC)),
        "expired": link(expires_at=datetime.now(UTC) - timedelta(minutes=1)),
        "draft request": link("draft"),
        "cancelled request": link("cancelled"),
        "archived client": link(client=archived),
    }


def test_every_unusable_link_gets_the_same_404(
    browser: TestClient, firm_id: UUID, client_id: UUID, staff_id: UUID
) -> None:
    answers = {
        name: (
            response.status_code,
            {k: v for k, v in response.json().items() if k != "request_id"},  # per call
            "set-cookie" in response.headers,
        )
        for name, token in _unusable_links(firm_id, client_id, staff_id).items()
        for response in [_start(browser, token)]
    }

    expected = answers["unknown"]
    assert expected[0] == 404
    assert expected[2] is False
    assert {name: answer for name, answer in answers.items() if answer != expected} == {}
    assert _sessions(firm_id) == []


def test_opening_the_link_with_a_get_never_starts_a_session(
    browser: TestClient, firm_id: UUID, link_token: str
) -> None:
    response = browser.get(f"{PORTAL}/session", params={"token": link_token})

    assert response.status_code == 405
    assert _sessions(firm_id) == []
    assert _link(firm_id, _sessions_request(firm_id)).use_count == 0


def _sessions_request(firm_id: UUID) -> UUID:
    with tenant_session(firm_id) as db:
        return db.execute(select(PortalLink.request_id)).scalar_one()


def test_a_token_in_the_body_is_capped(browser: TestClient) -> None:
    assert _start(browser, "x" * 101).status_code == 422


def test_starting_is_rate_limited_per_ip(browser: TestClient) -> None:
    for _ in range(10):
        assert _start(browser, new_token()[0]).status_code == 404

    refused = _start(browser, new_token()[0])

    assert (refused.status_code, refused.json()["code"]) == (429, "rate_limited")


def test_a_second_session_in_the_browser_replaces_the_first(
    browser: TestClient, firm_id: UUID, link_token: str
) -> None:
    first = _start(browser, link_token).cookies["cf_portal"]

    second = _start(browser, link_token).cookies["cf_portal"]

    assert [s.token_hash for s in _sessions(firm_id)] == [hash_token(second)]
    assert first != second


def test_a_link_rotated_after_the_lookup_starts_nothing(
    firm_id: UUID, request_id: UUID, link_token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The definer lookup ran before the rotate committed: the link row decides."""
    real = sessions.tenant_session

    def revoke_first(firm: UUID) -> Any:
        with tenant_session(firm) as db:
            db.execute(update(PortalLink).values(revoked_at=datetime.now(UTC)))
        return real(firm)

    monkeypatch.setattr(sessions, "tenant_session", revoke_first)

    with pytest.raises(sessions.PortalLinkInvalidError):
        sessions.start(link_token, RequestMeta())
    assert _sessions(firm_id) == []


# --- current_portal -----------------------------------------------------------------------------


def test_routes_need_a_live_portal_session(
    app: FastAPI, firm_id: UUID, client_id: UUID, staff_id: UUID, request_id: UUID
) -> None:
    expired = _portal_client(
        app, firm_id, request_id, expires_at=datetime.now(UTC) - timedelta(seconds=1)
    )
    rotated = make_request(firm_id, client_id, staff_id, status="sent")
    revoked_link = _portal_client(
        app,
        firm_id,
        rotated,
        link_id=make_portal_link(firm_id, rotated, revoked_at=datetime.now(UTC)),
    )
    nobody = csrf_browser(app)
    garbage = csrf_browser(app)
    garbage.cookies.set("cf_portal", "garbage")
    staff_only = csrf_browser(app)
    staff_token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, staff_id, token_hash=hash_token(staff_token), mfa_verified=True)
    staff_only.cookies.set("cf_session", staff_token)

    answers = [
        (response.status_code, response.json()["code"], response.json()["detail"])
        for b in (expired, revoked_link, nobody, garbage, staff_only)
        for response in [b.get(f"{PORTAL}/request")]
    ]

    assert answers[0][0] == 401
    assert all(answer == answers[0] for answer in answers)


def test_a_session_ends_when_its_request_is_cancelled(
    app: FastAPI, firm_id: UUID, request_id: UUID
) -> None:
    portal = _portal_client(app, firm_id, request_id)
    assert portal.get(f"{PORTAL}/request").status_code == 200

    with tenant_session(firm_id) as db:
        db.execute(
            update(DocumentRequest).values(status="cancelled", cancelled_at=datetime.now(UTC))
        )

    assert portal.get(f"{PORTAL}/request").status_code == 401


def test_a_client_session_slides_up_to_its_cap(
    app: FastAPI, firm_id: UUID, request_id: UUID
) -> None:
    now = datetime.now(UTC)
    portal = _portal_client(app, firm_id, request_id, expires_at=now + timedelta(minutes=10))

    portal.get(f"{PORTAL}/request")

    (session,) = _sessions(firm_id)
    slid_to = session.expires_at
    assert now + timedelta(hours=2) <= slid_to <= datetime.now(UTC) + timedelta(hours=2)


def test_sliding_never_passes_twelve_hours_from_the_start(
    app: FastAPI, firm_id: UUID, request_id: UUID
) -> None:
    started = datetime.now(UTC) - timedelta(hours=11)
    portal = _portal_client(
        app,
        firm_id,
        request_id,
        created_at=started,
        expires_at=started + timedelta(hours=11, minutes=5),
    )

    assert portal.get(f"{PORTAL}/request").status_code == 200

    (session,) = _sessions(firm_id)
    assert session.expires_at == started + timedelta(hours=12)


def test_a_preview_does_not_slide(
    app: FastAPI, firm_id: UUID, staff_id: UUID, request_id: UUID
) -> None:
    ends = datetime.now(UTC) + timedelta(minutes=10)
    portal = _portal_client(app, firm_id, request_id, created_by_staff=staff_id, expires_at=ends)

    assert portal.get(f"{PORTAL}/request").json()["is_preview"] is True

    (session,) = _sessions(firm_id)
    assert session.expires_at == ends


# --- GET /portal/request ------------------------------------------------------------------------


def test_the_view_shows_the_request_its_items_and_the_clients_uploads(
    app: FastAPI, firm_id: UUID, client_id: UUID, staff_id: UUID, request_id: UUID
) -> None:
    bank = make_request_item(firm_id, request_id, 0, help_text="All accounts", allow_multiple=False)
    receipts = make_request_item(
        firm_id,
        request_id,
        1,
        title="Receipts",
        required=False,
        allow_multiple=True,
        status="rejected",
        status_note="Too blurry",
    )
    payroll = make_request_item(
        firm_id,
        request_id,
        2,
        title="Payroll",
        status="not_applicable",
        status_note="Internal: client has no staff",
    )
    shown = make_upload(firm_id, request_id, bank, original_filename="march.pdf", status="clean")
    make_upload(firm_id, request_id, bank, status="deleted", deleted_at=datetime.now(UTC))
    make_upload(firm_id, request_id, bank, status="abandoned")
    make_upload(firm_id, request_id, bank, uploaded_by_kind="staff", uploaded_by_user=staff_id)
    other_request = make_request(firm_id, client_id, staff_id, status="sent")
    make_request_item(firm_id, other_request, 0, title="Someone else's item")

    response = _portal_client(app, firm_id, request_id).get(f"{PORTAL}/request")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["firm"] == {"name": "Archer & Co", "is_demo": False}
    assert body["request"]["title"] == "Q1 bookkeeping"
    assert body["request"]["status"] == "sent"
    assert body["is_preview"] is False
    assert [item["id"] for item in body["items"]] == [str(bank), str(receipts), str(payroll)]
    first, second, third = body["items"]
    assert (first["allow_multiple"], second["allow_multiple"]) == (False, True)
    assert first["help_text"] == "All accounts"
    assert first["uploads"] == [
        {
            "id": str(shown),
            "filename": "march.pdf",
            "state": "looks_good",
            "removable": False,  # not sent through this session's link
            "warning": None,
        }
    ]
    assert (second["status"], second["status_note"], second["required"]) == (
        "rejected",
        "Too blurry",
        False,
    )
    assert third["status_note"] is None  # staff notes on not-applicable items stay internal


@pytest.mark.parametrize(
    ("upload_status", "item_status", "state"),
    [
        ("pending_upload", "missing", "uploading"),
        ("scanning", "missing", "checking"),
        ("clean", "received", "looks_good"),
        ("clean", "accepted", "accepted"),
        ("clean", "rejected", "rejected_by_staff"),
        ("infected", "missing", "file_rejected"),
        ("rejected_type", "missing", "file_rejected"),
    ],
)
def test_each_upload_status_has_a_client_state(
    upload_status: str, item_status: str, state: str
) -> None:
    from app.modules.portal.service import upload_state  # noqa: PLC0415 - pure function

    assert upload_state(upload_status, item_status) == state


# --- logout and ending previews -----------------------------------------------------------------


def test_logout_ends_the_session(app: FastAPI, firm_id: UUID, request_id: UUID) -> None:
    portal = _portal_client(app, firm_id, request_id)

    response = portal.post(f"{PORTAL}/logout")

    assert response.status_code == 204
    assert 'cf_portal=""' in response.headers["set-cookie"]
    assert _sessions(firm_id) == []


def _password_for(user_id: UUID) -> dict[str, str]:
    """Gives the member a password; returns what they sign in with."""
    with system_session() as db:
        user = db.execute(select(User).where(User.id == user_id)).scalar_one()
        user.password_hash = hash_password(PASSWORD)
        user.email_verified_at = datetime.now(UTC)
        return {"email": user.email, "password": PASSWORD}


def test_staff_logout_ends_their_previews_only(
    app: FastAPI, firm_id: UUID, staff_id: UUID, request_id: UUID
) -> None:
    colleague = make_staff(firm_id, "staff")
    make_portal_session(firm_id, request_id, created_by_staff=staff_id)
    kept = make_portal_session(firm_id, request_id, created_by_staff=colleague)
    staff = csrf_browser(app)
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, staff_id, token_hash=hash_token(token), mfa_verified=True)
    staff.cookies.set("cf_session", token)

    assert staff.post("/api/v1/auth/logout").status_code == 204

    assert [s.token_hash for s in _sessions(firm_id)] == [kept]


def test_signing_in_ends_previews_left_open(
    app: FastAPI, firm_id: UUID, staff_id: UUID, request_id: UUID
) -> None:
    """The caller's own anywhere, and the one in this browser whoever opened it."""
    colleague = make_staff(firm_id, "staff")
    raw, left_open = new_token()
    make_portal_session(firm_id, request_id, created_by_staff=colleague, token_hash=left_open)
    make_portal_session(firm_id, request_id, created_by_staff=staff_id)
    elsewhere = make_portal_session(firm_id, request_id, created_by_staff=colleague)
    body = _password_for(staff_id)
    browser = csrf_browser(app)
    browser.cookies.set("cf_portal", raw)

    refused = browser.post("/api/v1/auth/login", json=body | {"password": "not the password"})
    before = len(_sessions(firm_id))
    allowed = browser.post("/api/v1/auth/login", json=body)

    assert (refused.status_code, before, allowed.status_code) == (401, 3, 200)
    assert [s.token_hash for s in _sessions(firm_id)] == [elsewhere]


def test_signing_in_survives_a_preview_that_cannot_be_ended(
    app: FastAPI, staff_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(_token: str) -> None:
        raise SQLAlchemyError

    monkeypatch.setattr(sessions, "end_preview", down)
    browser = csrf_browser(app)
    browser.cookies.set("cf_portal", "x" * 43)

    assert browser.post("/api/v1/auth/login", json=_password_for(staff_id)).status_code == 200


def test_signing_in_keeps_a_clients_session(
    app: FastAPI, firm_id: UUID, staff_id: UUID, request_id: UUID
) -> None:
    raw, token_hash = new_token()
    link_id = make_portal_link(firm_id, request_id)
    make_portal_session(firm_id, request_id, link_id=link_id, token_hash=token_hash)
    body = _password_for(staff_id)
    browser = csrf_browser(app)
    browser.cookies.set("cf_portal", raw)

    assert browser.post("/api/v1/auth/login", json=body).status_code == 200

    assert [s.token_hash for s in _sessions(firm_id)] == [token_hash]


def test_a_password_reset_ends_the_users_previews(
    firm_id: UUID, staff_id: UUID, request_id: UUID
) -> None:
    make_portal_session(firm_id, request_id, created_by_staff=staff_id)
    raw, token_hash = new_token()
    with system_session() as db:
        db.add(
            AuthToken(
                purpose=RESET_PASSWORD,
                user_id=staff_id,
                firm_id=firm_id,
                token_hash=token_hash,
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )

    reset_password(raw, "a much better passphrase now", RequestMeta())

    assert _sessions(firm_id) == []


# --- cleanup ------------------------------------------------------------------------------------


def test_purge_deletes_expired_sessions_in_every_firm(
    firm_id: UUID, staff_id: UUID, request_id: UUID
) -> None:
    other = make_firm()
    other_request = make_request(other, make_client(other), make_staff(other), status="sent")
    past = datetime.now(UTC) - timedelta(minutes=5)
    for firm, request in ((firm_id, request_id), (other, other_request)):
        link = make_portal_link(firm, request)
        make_portal_session(
            firm, request, link_id=link, created_at=past - timedelta(hours=1), expires_at=past
        )
    make_portal_session(
        firm_id,
        request_id,
        created_by_staff=staff_id,
        created_at=past - timedelta(hours=1),
        expires_at=past,
    )
    live = make_portal_session(firm_id, request_id, created_by_staff=staff_id)

    assert sessions.purge_expired(datetime.now(UTC)) == (3, 3)

    assert [s.token_hash for s in _sessions(firm_id)] == [live]
    assert _sessions(other) == []


def test_purge_works_in_batches(firm_id: UUID, staff_id: UUID, request_id: UUID) -> None:
    past = datetime.now(UTC) - timedelta(minutes=5)
    for _ in range(3):
        make_portal_session(
            firm_id,
            request_id,
            created_by_staff=staff_id,
            created_at=past - timedelta(hours=1),
            expires_at=past,
        )

    assert sessions.purge_expired(datetime.now(UTC), batch=2) == (2, 2)
    assert len(_sessions(firm_id)) == 1


def test_the_hourly_task_purges_batch_after_batch(
    firm_id: UUID, staff_id: UUID, request_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.workers.tasks.portal import purge_expired_sessions  # noqa: PLC0415

    monkeypatch.setattr(sessions, "PURGE_BATCH", 2)
    calls: list[int] = []
    real = sessions.purge_expired

    def small_batches(before: datetime, batch: int = 2) -> tuple[int, int]:
        calls.append(batch)
        return real(before, 2)

    monkeypatch.setattr(sessions, "purge_expired", small_batches)
    past = datetime.now(UTC) - timedelta(minutes=5)
    for _ in range(5):
        make_portal_session(
            firm_id,
            request_id,
            created_by_staff=staff_id,
            created_at=past - timedelta(hours=1),
            expires_at=past,
        )

    purge_expired_sessions()

    assert _sessions(firm_id) == []
    assert len(calls) == 3  # 2 + 2 + 1


def test_one_firms_failure_does_not_stop_the_others(
    firm_id: UUID, staff_id: UUID, request_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = make_firm()
    other_request = make_request(other, make_client(other), make_staff(other), status="sent")
    past = datetime.now(UTC) - timedelta(minutes=5)
    for firm, request in ((firm_id, request_id), (other, other_request)):
        make_portal_session(
            firm,
            request,
            link_id=make_portal_link(firm, request),
            created_at=past - timedelta(hours=1),
            expires_at=past,
        )
    real = sessions.tenant_session

    def broken_for_first(firm: UUID) -> Any:
        if firm == firm_id:
            raise SQLAlchemyError("boom")
        return real(firm)

    monkeypatch.setattr(sessions, "tenant_session", broken_for_first)

    assert sessions.purge_expired(datetime.now(UTC)) == (2, 1)
    monkeypatch.undo()
    assert len(_sessions(firm_id)) == 1
    assert _sessions(other) == []
