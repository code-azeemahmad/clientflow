"""Staff notifications (FR-NOT-01, docs/api.md "Notifications"): who gets them, the four
events that create them, and the list / mark-read API. Real database (app role, RLS)."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, delete, select, update

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.request_context import RequestMeta
from app.core.security import hash_token
from app.integrations.scanner.fake import EICAR
from app.integrations.storage import get_storage
from app.integrations.storage.fake import FakeStorage
from app.main import create_app
from app.modules.firms.models import Firm, Membership
from app.modules.notifications.models import Notification
from app.modules.notifications.service import notify_request
from app.modules.portal.service import propose_not_applicable
from app.modules.portal.sessions import PortalContext
from app.modules.requests.models import DocumentRequest
from app.modules.uploads import scanning
from app.modules.uploads.models import object_key
from tests.factories import (
    make_client,
    make_firm,
    make_portal_link,
    make_request,
    make_request_item,
    make_staff,
    make_staff_session,
    make_upload,
)
from tests.support import csrf_browser

API = "/api/v1"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64


@dataclass(frozen=True)
class Env:
    app: FastAPI
    firm_id: UUID
    owner_id: UUID
    member_id: UUID
    client_id: UUID

    def browser(self, user_id: UUID) -> TestClient:
        token = uuid4().hex + uuid4().hex[:11]
        make_staff_session(self.firm_id, user_id, token_hash=hash_token(token), mfa_verified=True)
        browser = csrf_browser(self.app)
        browser.cookies.set("cf_session", token)
        return browser

    def request(self, **overrides: Any) -> UUID:
        values = {"status": "in_progress", "title": "Q1 bookkeeping"} | overrides
        return make_request(self.firm_id, self.client_id, self.owner_id, **values)


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    get_settings.cache_clear()
    return create_app()


@pytest.fixture
def env(app: FastAPI) -> Env:
    firm_id = make_firm()
    return Env(
        app,
        firm_id,
        make_staff(firm_id, "owner"),
        make_staff(firm_id, "staff"),
        make_client(firm_id, display_name="Acme Ltd"),
    )


def _inbox(firm_id: UUID) -> list[tuple[UUID, str, str]]:
    """(recipient, kind, title) of every notification of the firm, by recipient and kind."""
    with tenant_session(firm_id) as db:
        rows = db.execute(select(Notification.user_id, Notification.kind, Notification.title)).all()
    return sorted((row.user_id, row.kind, row.title) for row in rows)


def _notify(env: Env, request_id: UUID, **kwargs: Any) -> None:
    with tenant_session(env.firm_id) as db:
        request = db.get(DocumentRequest, request_id)
        assert request is not None
        notify_request(db, request, "upload_received", item_title="Bank statements", **kwargs)


def _seed(env: Env, user_id: UUID, count: int, **overrides: Any) -> list[UUID]:
    """`count` notifications for `user_id`, one second apart, oldest first."""
    start = datetime.now(UTC) - timedelta(hours=1)
    ids = [uuid4() for _ in range(count)]
    with tenant_session(env.firm_id) as db:
        for n, notification_id in enumerate(ids):
            db.add(
                Notification(
                    id=notification_id,
                    firm_id=env.firm_id,
                    user_id=user_id,
                    kind="upload_received",
                    title=f"Notification {n}",
                    link_path="/requests",
                    created_at=start + timedelta(seconds=n),
                    **overrides,
                )
            )
    return ids


# --- recipients and titles ----------------------------------------------------------------------


def test_the_assignee_alone_is_notified(env: Env) -> None:
    request_id = env.request(assigned_user_id=env.member_id)

    _notify(env, request_id)

    assert _inbox(env.firm_id) == [
        (env.member_id, "upload_received", "Acme Ltd uploaded Bank statements")
    ]


def test_everyone_is_notified_when_nobody_is_assigned(env: Env) -> None:
    request_id = env.request()

    _notify(env, request_id)

    assert {user for user, _, _ in _inbox(env.firm_id)} == {env.owner_id, env.member_id}


def test_the_staff_member_who_caused_it_is_not_notified(env: Env) -> None:
    unassigned, own = env.request(), env.request(assigned_user_id=env.owner_id)

    _notify(env, unassigned, actor_id=env.owner_id)
    _notify(env, own, actor_id=env.owner_id)

    assert [user for user, _, _ in _inbox(env.firm_id)] == [env.member_id]


def test_titles_are_one_line_and_capped(env: Env) -> None:
    request_id = env.request()
    with tenant_session(env.firm_id) as db:
        request = db.get(DocumentRequest, request_id)
        assert request is not None
        notify_request(db, request, "item_na_proposed", item_title="Bank\nstatements " + "x" * 300)

    title = _inbox(env.firm_id)[0][2]
    assert title.startswith("Acme Ltd says they don't have Bank statements x")
    assert "\n" not in title
    assert len(title) <= 200
    assert title.endswith("…")


def test_repeated_unread_news_is_one_row_moved_to_the_top(env: Env) -> None:
    request_id = env.request(assigned_user_id=env.member_id)
    _notify(env, request_id, payload={"upload_id": "first"})
    with tenant_session(env.firm_id) as db:
        db.execute(update(Notification).values(created_at=datetime.now(UTC) - timedelta(days=1)))

    _notify(env, request_id, payload={"upload_id": "second"})

    with tenant_session(env.firm_id) as db:
        row = db.execute(select(Notification.payload, Notification.created_at)).one()
    assert row.payload["upload_id"] == "second"
    assert row.created_at > datetime.now(UTC) - timedelta(hours=1)


def test_news_after_the_last_was_read_is_a_new_row(env: Env) -> None:
    request_id = env.request(assigned_user_id=env.member_id)
    _notify(env, request_id)
    with tenant_session(env.firm_id) as db:
        db.execute(update(Notification).values(read_at=datetime.now(UTC)))

    _notify(env, request_id)

    assert len(_inbox(env.firm_id)) == 2


# --- the events ---------------------------------------------------------------------------------


def _scanning_upload(env: Env, request_id: UUID, item_id: UUID, data: bytes) -> UUID:
    upload_id = make_upload(
        env.firm_id,
        request_id,
        item_id,
        status="scanning",
        declared_content_type="image/png",
        size_bytes=len(data),
        completed_at=datetime.now(UTC),
    )
    storage = get_storage()
    assert isinstance(storage, FakeStorage)
    storage.put(object_key(env.firm_id, request_id, upload_id), data, "image/png")
    with tenant_session(env.firm_id) as db:  # `/complete` counted it
        db.execute(update(Firm).values(storage_bytes_used=Firm.storage_bytes_used + len(data)))
    return upload_id


def test_a_clean_scan_tells_staff_a_document_arrived(env: Env) -> None:
    request_id = env.request(assigned_user_id=env.member_id)
    item_id = make_request_item(env.firm_id, request_id, 0, title="Bank statements")
    upload_id = _scanning_upload(env, request_id, item_id, PNG)

    assert scanning.scan(env.firm_id, upload_id) == "clean"

    assert _inbox(env.firm_id) == [
        (env.member_id, "upload_received", "Acme Ltd uploaded Bank statements")
    ]
    with tenant_session(env.firm_id) as db:
        payload = db.execute(select(Notification.payload)).scalar_one()
    assert payload == {"request_id": str(request_id), "upload_id": str(upload_id)}


def test_an_infected_file_is_reported(env: Env) -> None:
    request_id = env.request(assigned_user_id=env.member_id)
    item_id = make_request_item(env.firm_id, request_id, 0, title="Bank statements")
    upload_id = _scanning_upload(env, request_id, item_id, EICAR)

    assert scanning.scan(env.firm_id, upload_id) == "infected"

    assert _inbox(env.firm_id) == [
        (
            env.member_id,
            "upload_infected",
            "Acme Ltd's file for Bank statements was infected and removed",
        )
    ]


def test_a_wrongly_typed_file_and_a_closed_request_notify_nobody(env: Env) -> None:
    request_id = env.request()
    item_id = make_request_item(env.firm_id, request_id, 0)
    wrong_type = _scanning_upload(env, request_id, item_id, b"%PDF-1.7 not a png")
    closed = env.request(status="cancelled")
    late = _scanning_upload(env, closed, make_request_item(env.firm_id, closed, 0), PNG)

    assert scanning.scan(env.firm_id, wrong_type) == "rejected_type"
    assert scanning.scan(env.firm_id, late) == "clean"

    assert _inbox(env.firm_id) == []


def test_a_client_saying_they_dont_have_a_document_is_reported(env: Env) -> None:
    request_id = env.request(assigned_user_id=env.member_id)
    item_id = make_request_item(env.firm_id, request_id, 0, title="P60")
    link_id = make_portal_link(env.firm_id, request_id)
    portal = PortalContext(uuid4(), env.firm_id, request_id, link_id, env.client_id)

    propose_not_applicable(portal, item_id, "I was self-employed all year", RequestMeta())

    assert _inbox(env.firm_id) == [
        (env.member_id, "item_na_proposed", "Acme Ltd says they don't have P60")
    ]


def test_completing_a_request_tells_the_others(env: Env) -> None:
    request_id = env.request()
    item_id = make_request_item(env.firm_id, request_id, 0, status="received")
    owner = env.browser(env.owner_id)

    response = owner.patch(
        f"{API}/requests/{request_id}/items/{item_id}", json={"status": "accepted"}
    )

    assert response.json()["request"]["status"] == "complete"
    assert _inbox(env.firm_id) == [
        (env.member_id, "request_complete", "Acme Ltd: Q1 bookkeeping is complete")
    ]


# --- the API ------------------------------------------------------------------------------------


def test_the_list_is_the_callers_own_newest_first_with_the_unread_count(env: Env) -> None:
    mine = _seed(env, env.member_id, 3)
    _seed(env, env.member_id, 1, read_at=datetime.now(UTC) - timedelta(hours=2))
    _seed(env, env.owner_id, 2)  # someone else's

    response = env.browser(env.member_id).get(f"{API}/notifications")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-unread-count"] == "3"
    items = response.json()["items"]
    assert len(items) == 4
    unread = [item["id"] for item in items if item["read_at"] is None]
    assert unread == [str(i) for i in reversed(mine)]
    assert set(items[0]) == {"id", "kind", "title", "link_path", "payload", "read_at", "created_at"}


def test_unread_only_and_pages(env: Env) -> None:
    unread = _seed(env, env.member_id, 5)
    _seed(env, env.member_id, 2, read_at=datetime.now(UTC))
    browser = env.browser(env.member_id)

    first = browser.get(f"{API}/notifications", params={"unread": "true", "limit": 2}).json()
    second = browser.get(
        f"{API}/notifications",
        params={"unread": "true", "limit": 2, "cursor": first["next_cursor"]},
    ).json()
    third = browser.get(
        f"{API}/notifications",
        params={"unread": "true", "limit": 2, "cursor": second["next_cursor"]},
    ).json()

    pages = [first["items"], second["items"], third["items"]]
    assert [[item["id"] for item in page] for page in pages] == [
        [str(unread[4]), str(unread[3])],
        [str(unread[2]), str(unread[1])],
        [str(unread[0])],
    ]
    assert third["next_cursor"] is None


@pytest.mark.parametrize(
    "params",
    [{"cursor": "not-a-cursor"}, {"limit": 0}, {"limit": 101}, {"other": "x"}],
)
def test_bad_list_queries_are_refused(env: Env, params: dict[str, Any]) -> None:
    response = env.browser(env.member_id).get(f"{API}/notifications", params=params)

    assert response.status_code == 422


def test_marking_some_read_ignores_other_peoples(env: Env) -> None:
    mine = _seed(env, env.member_id, 3)
    theirs = _seed(env, env.owner_id, 1)
    browser = env.browser(env.member_id)

    response = browser.post(
        f"{API}/notifications/read", json={"ids": [str(mine[0]), str(theirs[0])]}
    )

    assert response.status_code == 204
    assert browser.get(f"{API}/notifications").headers["x-unread-count"] == "2"
    with tenant_session(env.firm_id) as db:
        their_read = db.execute(
            select(Notification.read_at).where(Notification.id == theirs[0])
        ).scalar_one()
    assert their_read is None


def test_marking_all_read(env: Env) -> None:
    _seed(env, env.member_id, 3)
    _seed(env, env.owner_id, 1)
    browser = env.browser(env.member_id)

    browser.post(f"{API}/notifications/read", json={"all": True})

    assert browser.get(f"{API}/notifications").headers["x-unread-count"] == "0"
    assert env.browser(env.owner_id).get(f"{API}/notifications").headers["x-unread-count"] == "1"


def test_already_read_notifications_keep_their_time(env: Env) -> None:
    when = datetime.now(UTC) - timedelta(days=1)
    _seed(env, env.member_id, 1, read_at=when)

    env.browser(env.member_id).post(f"{API}/notifications/read", json={"all": True})

    with tenant_session(env.firm_id) as db:
        assert db.execute(select(Notification.read_at)).scalar_one() == when


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"all": False},
        {"ids": [], "all": False},
        {"ids": [str(uuid4())], "all": True},
        {"ids": [str(uuid4()) for _ in range(101)]},
        {"all": True, "extra": 1},
    ],
    ids=["empty", "all false", "no ids", "both", "too many", "unknown field"],
)
def test_bad_mark_read_bodies_are_refused(env: Env, body: dict[str, Any]) -> None:
    response = env.browser(env.member_id).post(f"{API}/notifications/read", json=body)

    assert response.status_code == 422


def test_a_removed_member_loses_their_notifications(env: Env) -> None:
    """The (firm_id, user_id) FK onto memberships cascades (docs/database.md)."""
    _seed(env, env.member_id, 2)

    with tenant_session(env.firm_id) as db:
        db.execute(delete(Membership).where(Membership.user_id == env.member_id))

    assert _inbox(env.firm_id) == []
