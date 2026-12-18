"""Sending requests, rotating portal links and staff previews (T4.3, docs/api.md "Requests and
items", security.md §3): real database (app role, RLS), links checked through the definer
functions the portal will use."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, select, text

from app.core.config import get_settings
from app.core.db import system_session, tenant_session
from app.core.security import hash_token, new_token
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.portal import links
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
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, staff_id, token_hash=hash_token(token), mfa_verified=True)
    browser = csrf_browser(app)
    browser.cookies.set("cf_session", token)
    return browser


@pytest.fixture
def client_id(firm_id: UUID) -> UUID:
    return make_client(firm_id, email="alice@example.com")


def _request(firm_id: UUID, client_id: UUID, staff_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {"due_date": _today() + timedelta(days=10)}
    request_id = make_request(firm_id, client_id, staff_id, **(values | overrides))
    make_request_item(firm_id, request_id)
    return request_id


@pytest.fixture
def draft(firm_id: UUID, client_id: UUID, staff_id: UUID) -> UUID:
    return _request(firm_id, client_id, staff_id)


@pytest.fixture
def sent(firm_id: UUID, client_id: UUID, staff_id: UUID) -> UUID:
    return _request(firm_id, client_id, staff_id, status="sent", sent_at=datetime.now(UTC))


def _token(url: str) -> str:
    prefix = f"{str(get_settings().app_base_url).rstrip('/')}/p/"
    assert url.startswith(prefix)
    return url.removeprefix(prefix)


def _resolves(raw_token: str) -> bool:
    with system_session() as db:
        found = db.execute(
            text("SELECT * FROM resolve_portal_token(:h)"), {"h": hash_token(raw_token)}
        ).all()
    return bool(found)


def _session_resolves(token_hash: bytes) -> bool:
    with system_session() as db:
        found = db.execute(text("SELECT * FROM resolve_portal_session(:h)"), {"h": token_hash})
        return bool(found.all())


def _links(firm_id: UUID, request_id: UUID) -> list[PortalLink]:
    with tenant_session(firm_id) as db:
        return list(
            db.scalars(
                select(PortalLink)
                .where(PortalLink.request_id == request_id)
                .order_by(PortalLink.created_at, PortalLink.revoked_at.desc().nulls_last())
            )
        )


def _live_links(firm_id: UUID, request_id: UUID) -> list[PortalLink]:
    return [link for link in _links(firm_id, request_id) if link.revoked_at is None]


def _actions(firm_id: UUID) -> list[str]:
    with tenant_session(firm_id) as db:
        return list(db.scalars(select(AuditEvent.action).order_by(AuditEvent.id)))


def _request_row(firm_id: UUID, request_id: UUID) -> DocumentRequest:
    with tenant_session(firm_id) as db:
        return db.execute(
            select(DocumentRequest).where(DocumentRequest.id == request_id)
        ).scalar_one()


def _end_of_grace(due: date) -> datetime:
    """Midnight London time after the 14th day past `due`."""
    return datetime.combine(due + timedelta(days=15), time.min, LONDON).astimezone(UTC)


# --- send ---------------------------------------------------------------------------------------


def test_send_moves_the_draft_to_sent_and_returns_a_working_link(
    staff: TestClient, firm_id: UUID, draft: UUID
) -> None:
    response = staff.post(f"{REQUESTS}/{draft}/send")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert set(body) == {"sent_at", "url", "expires_at"}
    raw = _token(body["url"])
    assert _resolves(raw)
    row = _request_row(firm_id, draft)
    assert row.status == "sent"
    assert row.sent_at == datetime.fromisoformat(body["sent_at"])
    assert datetime.fromisoformat(body["expires_at"]) == _end_of_grace(row.due_date)
    assert _actions(firm_id) == ["request.sent"]


def test_only_the_tokens_hash_is_stored(staff: TestClient, firm_id: UUID, draft: UUID) -> None:
    raw = _token(staff.post(f"{REQUESTS}/{draft}/send").json()["url"])

    (link,) = _links(firm_id, draft)
    assert link.token_hash == hash_token(raw)
    assert raw.encode() not in link.token_hash
    assert len(raw) >= 43  # 256 bits, URL-safe base64


def test_sending_again_is_refused_and_keeps_the_link(
    staff: TestClient, firm_id: UUID, draft: UUID
) -> None:
    raw = _token(staff.post(f"{REQUESTS}/{draft}/send").json()["url"])

    response = staff.post(f"{REQUESTS}/{draft}/send")

    assert (response.status_code, response.json()["code"]) == (409, "request_already_sent")
    assert _resolves(raw)


@pytest.mark.parametrize("status", ["complete", "cancelled"])
def test_a_closed_request_cannot_be_sent(
    staff: TestClient, firm_id: UUID, client_id: UUID, staff_id: UUID, status: str
) -> None:
    request_id = _request(firm_id, client_id, staff_id, status=status)

    response = staff.post(f"{REQUESTS}/{request_id}/send")

    assert (response.status_code, response.json()["code"]) == (409, "request_closed")
    assert _links(firm_id, request_id) == []


def test_a_draft_past_its_due_date_is_not_sent(
    staff: TestClient, firm_id: UUID, client_id: UUID, staff_id: UUID
) -> None:
    request_id = _request(firm_id, client_id, staff_id, due_date=_today() - timedelta(days=1))

    response = staff.post(f"{REQUESTS}/{request_id}/send")

    assert response.status_code == 422
    assert response.json()["errors"][0]["code"] == "due_date_in_past"
    assert _request_row(firm_id, request_id).status == "draft"


def test_an_archived_clients_draft_is_not_sent(
    staff: TestClient, firm_id: UUID, staff_id: UUID
) -> None:
    archived = make_client(firm_id, archived_at=datetime.now(UTC))
    request_id = _request(firm_id, archived, staff_id)

    response = staff.post(f"{REQUESTS}/{request_id}/send")

    assert (response.status_code, response.json()["code"]) == (409, "client_archived")
    assert _links(firm_id, request_id) == []


def test_send_is_refused_when_the_plans_active_clients_are_used(
    staff: TestClient, firm_id: UUID, staff_id: UUID, draft: UUID
) -> None:
    for _ in range(10):  # trial: 10 active clients
        _request(firm_id, make_client(firm_id), staff_id, status="sent")

    response = staff.post(f"{REQUESTS}/{draft}/send")

    assert (response.status_code, response.json()["code"]) == (402, "plan_limit_exceeded")
    assert _request_row(firm_id, draft).status == "draft"
    assert _links(firm_id, draft) == []


def test_an_active_client_can_be_sent_another_request_at_the_limit(
    staff: TestClient, firm_id: UUID, client_id: UUID, staff_id: UUID, draft: UUID
) -> None:
    for _ in range(9):
        _request(firm_id, make_client(firm_id), staff_id, status="sent")
    _request(firm_id, client_id, staff_id, status="in_progress")

    assert staff.post(f"{REQUESTS}/{draft}/send").status_code == 200


def test_another_firms_request_is_not_found(staff: TestClient, staff_id: UUID) -> None:
    other = make_firm()
    other_request = _request(other, make_client(other), make_staff(other))

    for path in ("send", "portal-link", "preview-portal"):
        response = staff.post(f"{REQUESTS}/{other_request}/{path}")
        assert response.status_code == 404, path
    assert _links(other, other_request) == []


# --- rotate -------------------------------------------------------------------------------------


def test_rotating_revokes_the_old_link_and_its_sessions(
    staff: TestClient, firm_id: UUID, draft: UUID
) -> None:
    old = _token(staff.post(f"{REQUESTS}/{draft}/send").json()["url"])
    (old_link,) = _links(firm_id, draft)
    session = make_portal_session(firm_id, draft, link_id=old_link.id)
    assert _session_resolves(session)

    response = staff.post(f"{REQUESTS}/{draft}/portal-link")

    assert response.status_code == 200
    assert set(response.json()) == {"url", "expires_at"}
    new = _token(response.json()["url"])
    assert new != old
    assert _resolves(new)
    assert not _resolves(old)
    assert not _session_resolves(session)
    assert len(_live_links(firm_id, draft)) == 1
    assert _actions(firm_id) == ["request.sent", "portal.link_rotated"]


def test_a_draft_has_no_link_to_rotate(staff: TestClient, draft: UUID) -> None:
    response = staff.post(f"{REQUESTS}/{draft}/portal-link")

    assert (response.status_code, response.json()["code"]) == (409, "request_not_sent")


def test_a_cancelled_requests_link_cannot_be_rotated(
    staff: TestClient, firm_id: UUID, client_id: UUID, staff_id: UUID
) -> None:
    request_id = _request(firm_id, client_id, staff_id, status="cancelled")

    response = staff.post(f"{REQUESTS}/{request_id}/portal-link")

    assert (response.status_code, response.json()["code"]) == (409, "request_closed")


@pytest.mark.parametrize("status", ["in_progress", "complete"])
def test_in_progress_and_complete_requests_get_a_new_link(
    staff: TestClient, firm_id: UUID, client_id: UUID, staff_id: UUID, status: str
) -> None:
    request_id = _request(firm_id, client_id, staff_id, status=status)

    response = staff.post(f"{REQUESTS}/{request_id}/portal-link")

    assert response.status_code == 200
    assert _resolves(_token(response.json()["url"]))


def test_rotating_also_revokes_an_expired_link(
    staff: TestClient, firm_id: UUID, sent: UUID
) -> None:
    make_portal_link(firm_id, sent, expires_at=datetime.now(UTC) - timedelta(days=1))

    response = staff.post(f"{REQUESTS}/{sent}/portal-link")

    assert response.status_code == 200
    assert len(_live_links(firm_id, sent)) == 1


def test_an_overdue_requests_new_link_gets_the_full_grace_from_today(
    staff: TestClient, firm_id: UUID, client_id: UUID, staff_id: UUID
) -> None:
    request_id = _request(
        firm_id, client_id, staff_id, status="sent", due_date=_today() - timedelta(days=30)
    )

    response = staff.post(f"{REQUESTS}/{request_id}/portal-link")

    assert datetime.fromisoformat(response.json()["expires_at"]) == _end_of_grace(_today())


def test_a_concurrent_live_link_becomes_a_clean_conflict(
    firm_id: UUID, sent: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two transactions racing past the revoke: the partial unique index answers `409`."""
    make_portal_link(firm_id, sent)
    monkeypatch.setattr(links, "revoke_links", lambda *_args: None)

    with pytest.raises(links.LinkConflictError), tenant_session(firm_id) as db:
        request = db.execute(select(DocumentRequest).where(DocumentRequest.id == sent)).scalar_one()
        links.issue_link(db, request, datetime.now(UTC))


# --- preview ------------------------------------------------------------------------------------


def test_preview_sets_a_read_only_staff_session_cookie(
    staff: TestClient, firm_id: UUID, staff_id: UUID, draft: UUID
) -> None:
    response = staff.post(f"{REQUESTS}/{draft}/preview-portal")

    assert response.status_code == 200
    assert response.json() == {"redirect": "/p/preview"}
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("cf_portal=")
    for attribute in ("HttpOnly", "Max-Age=7200", "Path=/", "SameSite=lax", "Secure"):
        assert attribute in cookie
    raw = response.cookies["cf_portal"]
    with tenant_session(firm_id) as db:
        session = db.execute(select(PortalSession)).scalar_one()
    assert session.token_hash == hash_token(raw)
    assert (session.created_by_staff, session.link_id, session.request_id) == (
        staff_id,
        None,
        draft,
    )
    assert session.expires_at - session.created_at == timedelta(hours=2)
    assert _session_resolves(session.token_hash)
    assert _links(firm_id, draft) == []  # a preview never creates a link
    assert _actions(firm_id) == ["portal.preview_opened"]


def test_a_cancelled_request_cannot_be_previewed(
    staff: TestClient, firm_id: UUID, client_id: UUID, staff_id: UUID
) -> None:
    request_id = _request(firm_id, client_id, staff_id, status="cancelled")

    response = staff.post(f"{REQUESTS}/{request_id}/preview-portal")

    assert (response.status_code, response.json()["code"]) == (409, "request_closed")
    assert "set-cookie" not in response.headers


# --- other ways a link ends or moves -------------------------------------------------------------


def test_cancelling_revokes_the_link(staff: TestClient, firm_id: UUID, draft: UUID) -> None:
    raw = _token(staff.post(f"{REQUESTS}/{draft}/send").json()["url"])

    assert staff.post(f"{REQUESTS}/{draft}/cancel").status_code == 200

    assert not _resolves(raw)
    assert _live_links(firm_id, draft) == []


def test_archiving_the_client_revokes_the_links_of_cancelled_requests(
    staff: TestClient, firm_id: UUID, client_id: UUID, draft: UUID
) -> None:
    raw = _token(staff.post(f"{REQUESTS}/{draft}/send").json()["url"])

    response = staff.post(
        f"/api/v1/clients/{client_id}/archive", json={"cancel_open_requests": True}
    )

    assert response.status_code == 200
    assert _live_links(firm_id, draft) == []
    assert not _resolves(raw)


def test_changing_the_clients_email_revokes_all_their_links(
    staff: TestClient, firm_id: UUID, client_id: UUID, staff_id: UUID, draft: UUID
) -> None:
    second = _request(firm_id, client_id, staff_id)
    other_client = _request(firm_id, make_client(firm_id), staff_id)
    raws = [_token(staff.post(f"{REQUESTS}/{r}/send").json()["url"]) for r in (draft, second)]
    untouched = _token(staff.post(f"{REQUESTS}/{other_client}/send").json()["url"])

    response = staff.patch(f"/api/v1/clients/{client_id}", json={"email": "alice@new.example"})

    assert response.status_code == 200
    assert not any(_resolves(raw) for raw in raws)
    assert _resolves(untouched)


def test_other_client_edits_keep_the_links(staff: TestClient, client_id: UUID, draft: UUID) -> None:
    raw = _token(staff.post(f"{REQUESTS}/{draft}/send").json()["url"])

    for changes in ({"display_name": "Alice B. Archer"}, {"email": "ALICE@example.com"}):
        assert staff.patch(f"/api/v1/clients/{client_id}", json=changes).status_code == 200

    assert _resolves(raw)


def test_a_new_due_date_moves_the_live_links_expiry(
    staff: TestClient, firm_id: UUID, draft: UUID
) -> None:
    staff.post(f"{REQUESTS}/{draft}/send")
    new_due = _today() + timedelta(days=40)

    response = staff.patch(f"{REQUESTS}/{draft}", json={"due_date": new_due.isoformat()})

    assert response.status_code == 200
    (link,) = _live_links(firm_id, draft)
    assert link.expires_at == _end_of_grace(new_due)


def test_an_earlier_due_date_shortens_the_live_links_expiry(
    staff: TestClient, firm_id: UUID, client_id: UUID, staff_id: UUID
) -> None:
    request_id = _request(firm_id, client_id, staff_id, due_date=_today() + timedelta(days=60))
    staff.post(f"{REQUESTS}/{request_id}/send")
    new_due = _today() + timedelta(days=3)

    staff.patch(f"{REQUESTS}/{request_id}", json={"due_date": new_due.isoformat()})

    (link,) = _live_links(firm_id, request_id)
    assert link.expires_at == _end_of_grace(new_due)


def test_the_token_never_reaches_the_audit_log(
    staff: TestClient, firm_id: UUID, draft: UUID
) -> None:
    sent_raw = _token(staff.post(f"{REQUESTS}/{draft}/send").json()["url"])
    rotated_raw = _token(staff.post(f"{REQUESTS}/{draft}/portal-link").json()["url"])
    preview_raw = staff.post(f"{REQUESTS}/{draft}/preview-portal").cookies["cf_portal"]

    with tenant_session(firm_id) as db:
        events = db.execute(select(AuditEvent)).scalars().all()
        dumped = " ".join(
            repr({c.key: getattr(e, c.key) for c in e.__table__.columns}) for e in events
        )
    assert len(events) == 3
    for raw in (sent_raw, rotated_raw, preview_raw):
        assert raw not in dumped


def test_link_writes_are_rate_limited_per_firm(staff: TestClient, draft: UUID) -> None:
    for _ in range(30):  # LINK_WRITE_RATE: 30 a minute, shared by send, rotate and preview
        assert staff.post(f"{REQUESTS}/{draft}/preview-portal").status_code == 200

    refused = staff.post(f"{REQUESTS}/{draft}/send")

    assert (refused.status_code, refused.json()["code"]) == (429, "rate_limited")


def test_an_archived_clients_complete_request_cannot_be_previewed(
    staff: TestClient, firm_id: UUID, staff_id: UUID
) -> None:
    archived = make_client(firm_id, archived_at=datetime.now(UTC))
    request_id = _request(firm_id, archived, staff_id, status="complete")

    response = staff.post(f"{REQUESTS}/{request_id}/preview-portal")

    assert (response.status_code, response.json()["code"]) == (409, "client_archived")
    assert "set-cookie" not in response.headers


def test_a_preview_ends_the_browsers_earlier_portal_session(
    staff: TestClient, firm_id: UUID, sent: UUID
) -> None:
    raw, token_hash = new_token()
    make_portal_session(
        firm_id, sent, link_id=make_portal_link(firm_id, sent), token_hash=token_hash
    )
    staff.cookies.set("cf_portal", raw)

    assert staff.post(f"{REQUESTS}/{sent}/preview-portal").status_code == 200

    with tenant_session(firm_id) as db:
        hashes = list(db.scalars(select(PortalSession.token_hash)))
    assert token_hash not in hashes
    assert len(hashes) == 1
