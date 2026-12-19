"""Portal uploads and "I don't have this" (T4.5, docs/api.md "Client portal", architecture.md
§7, D-36): real database (app role, RLS), fake storage."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, select, update

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.request_context import RequestMeta
from app.core.security import new_token
from app.integrations.storage import get_storage
from app.integrations.storage.base import (
    ObjectChangedError,
    ObjectNotFoundError,
    StorageError,
    staging_key,
)
from app.integrations.storage.fake import FakeStorage
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.firms.models import Firm
from app.modules.portal.models import PortalLink, PortalSession
from app.modules.portal.service import propose_not_applicable
from app.modules.portal.sessions import PortalSessionError, resolve
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.uploads import scanning
from app.modules.uploads import service as uploads_service
from app.modules.uploads.models import MAX_UPLOAD_BYTES, Upload, object_key
from app.workers.tasks import uploads as upload_tasks
from tests.factories import (
    make_client,
    make_firm,
    make_portal_link,
    make_portal_session,
    make_request,
    make_request_item,
    make_staff,
    make_upload,
)
from tests.support import csrf_browser

PORTAL = "/api/v1/portal"
PDF = b"%PDF-1.7 synthetic test document"


def _today() -> date:
    return datetime.now(UTC).date()


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    get_settings.cache_clear()
    return create_app()


@pytest.fixture
def storage() -> FakeStorage:
    found = get_storage()
    assert isinstance(found, FakeStorage)
    return found


@pytest.fixture
def scans(monkeypatch: pytest.MonkeyPatch) -> list[tuple[UUID, UUID]]:
    queued: list[tuple[UUID, UUID]] = []

    def record(firm_id: UUID, upload_id: UUID) -> bool:
        queued.append((firm_id, upload_id))
        return True

    monkeypatch.setattr(upload_tasks, "enqueue_scan", record)
    return queued


@pytest.fixture
def firm_id(db: Connection) -> UUID:
    return make_firm()


@pytest.fixture
def staff_id(firm_id: UUID) -> UUID:
    return make_staff(firm_id)


@pytest.fixture
def request_id(firm_id: UUID, staff_id: UUID) -> UUID:
    return make_request(
        firm_id,
        make_client(firm_id),
        staff_id,
        status="sent",
        sent_at=datetime.now(UTC),
        due_date=_today() + timedelta(days=10),
    )


@pytest.fixture
def item_id(firm_id: UUID, request_id: UUID) -> UUID:
    return make_request_item(firm_id, request_id, 0, allow_multiple=False)


@pytest.fixture
def link_id(firm_id: UUID, request_id: UUID) -> UUID:
    return make_portal_link(firm_id, request_id)


def _browser(app: FastAPI, firm_id: UUID, request_id: UUID, **session: Any) -> TestClient:
    raw, token_hash = new_token()
    make_portal_session(firm_id, request_id, token_hash=token_hash, **session)
    browser = csrf_browser(app)
    browser.cookies.set("cf_portal", raw)
    return browser


@pytest.fixture
def portal(app: FastAPI, firm_id: UUID, request_id: UUID, link_id: UUID) -> TestClient:
    return _browser(app, firm_id, request_id, link_id=link_id)


@dataclass(frozen=True)
class Env:
    """One client session on a sent request with one (single-file) item, fake storage, and
    the scans queued."""

    app: FastAPI
    portal: TestClient
    storage: FakeStorage
    scans: list[tuple[UUID, UUID]]
    firm_id: UUID
    staff_id: UUID
    request_id: UUID
    item_id: UUID
    link_id: UUID

    def start(self, **changes: Any) -> str:
        return _started(self.portal, self.item_id, **changes)

    def put(
        self, upload_id: str, data: bytes = PDF, content_type: str | None = "application/pdf"
    ) -> None:
        key = staging_key(object_key(self.firm_id, self.request_id, UUID(upload_id)))
        self.storage.put(key, data, content_type)

    def complete(self, upload_id: str) -> Any:
        return self.portal.post(f"{PORTAL}/uploads/{upload_id}/complete")

    def preview(self) -> TestClient:
        return _browser(self.app, self.firm_id, self.request_id, created_by_staff=self.staff_id)


@pytest.fixture
def env(  # noqa: PLR0913, PLR0917 - the fixture that bundles the others
    app: FastAPI,
    portal: TestClient,
    storage: FakeStorage,
    scans: list[tuple[UUID, UUID]],
    firm_id: UUID,
    staff_id: UUID,
    request_id: UUID,
    item_id: UUID,
    link_id: UUID,
) -> Env:
    return Env(app, portal, storage, scans, firm_id, staff_id, request_id, item_id, link_id)


def _body(item_id: UUID, **changes: Any) -> dict[str, Any]:
    return {
        "item_id": str(item_id),
        "filename": "march statement.pdf",
        "content_type": "application/pdf",
        "size_bytes": len(PDF),
    } | changes


def _upload(firm_id: UUID, upload_id: UUID | str) -> Upload:
    with tenant_session(firm_id) as db:
        return db.execute(select(Upload).where(Upload.id == UUID(str(upload_id)))).scalar_one()


def _uploads(firm_id: UUID) -> list[Upload]:
    with tenant_session(firm_id) as db:
        return list(db.scalars(select(Upload)))


def _used(firm_id: UUID) -> int:
    with tenant_session(firm_id) as db:
        return db.execute(select(Firm.storage_bytes_used)).scalar_one()


def _item(firm_id: UUID, item_id: UUID) -> RequestItem:
    with tenant_session(firm_id) as db:
        return db.execute(select(RequestItem).where(RequestItem.id == item_id)).scalar_one()


def _set(firm_id: UUID, model: Any, **values: Any) -> None:
    with tenant_session(firm_id) as db:
        db.execute(update(model).values(**values))


def _actions(firm_id: UUID) -> list[str]:
    with tenant_session(firm_id) as db:
        return list(db.scalars(select(AuditEvent.action).order_by(AuditEvent.id)))


def _started(portal: TestClient, item_id: UUID, **changes: Any) -> str:
    response = portal.post(f"{PORTAL}/uploads", json=_body(item_id, **changes))
    assert response.status_code == 201, response.json()
    return str(response.json()["upload_id"])


# --- POST /portal/uploads -----------------------------------------------------------------------


def test_presign_records_a_pending_upload_and_signs_a_put_to_the_staging_key(env: Env) -> None:
    response = env.portal.post(
        f"{PORTAL}/uploads", json=_body(env.item_id, filename="C:\\docs\\a.pdf")
    )

    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["headers"] == {"Content-Type": "application/pdf"}
    assert body["url"]
    expires = datetime.fromisoformat(body["expires_at"])
    assert timedelta(minutes=4) < expires - datetime.now(UTC) <= timedelta(minutes=5)
    upload = _upload(env.firm_id, body["upload_id"])
    assert (upload.status, upload.link_id, upload.item_id) == (
        "pending_upload",
        env.link_id,
        env.item_id,
    )
    assert upload.original_filename == "a.pdf"  # display only: the last path part
    assert upload.object_key == object_key(env.firm_id, env.request_id, upload.id)
    (signed,) = env.storage.presigned
    assert (signed.method, signed.key, signed.expires_seconds, signed.content_type) == (
        "PUT",
        staging_key(upload.object_key),
        300,
        "application/pdf",
    )


def test_a_preview_cannot_upload(env: Env) -> None:
    response = env.preview().post(f"{PORTAL}/uploads", json=_body(env.item_id))

    assert (response.status_code, response.json()["code"]) == (403, "preview_read_only")
    assert _uploads(env.firm_id) == []


def test_another_requests_item_is_not_found(env: Env) -> None:
    other = make_request(env.firm_id, make_client(env.firm_id), env.staff_id, status="sent")
    foreign = make_request_item(env.firm_id, other, 0)

    for item in (foreign, uuid4()):
        response = env.portal.post(f"{PORTAL}/uploads", json=_body(item))
        assert (response.status_code, response.json()["code"]) == (404, "not_found")


@pytest.mark.parametrize("status", ["accepted", "not_applicable"])
def test_a_done_item_takes_no_upload(env: Env, status: str) -> None:
    _set(env.firm_id, RequestItem, status=status)

    response = env.portal.post(f"{PORTAL}/uploads", json=_body(env.item_id))

    assert (response.status_code, response.json()["code"]) == (409, "item_closed")


def test_a_single_file_item_takes_one_upload_until_rejected(env: Env) -> None:
    env.start()

    second = env.portal.post(f"{PORTAL}/uploads", json=_body(env.item_id))
    assert (second.status_code, second.json()["code"]) == (409, "item_has_upload")

    _set(env.firm_id, RequestItem, status="rejected", status_note="Too blurry")
    assert env.portal.post(f"{PORTAL}/uploads", json=_body(env.item_id)).status_code == 201


def test_a_multi_file_item_takes_several(env: Env) -> None:
    _set(env.firm_id, RequestItem, allow_multiple=True)

    for _ in range(3):
        env.start()


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"size_bytes": 0}, "size_bytes"),
        ({"size_bytes": MAX_UPLOAD_BYTES + 1}, "size_bytes"),
        ({"content_type": "text/html"}, "content_type"),
        ({"filename": "  "}, "filename"),
        ({"filename": "bad\u0000name.pdf"}, "filename"),
        ({"filename": "a" * 256}, "filename"),
        ({"object_key": "firms/x"}, "object_key"),
    ],
)
def test_presign_validates_the_body(env: Env, changes: dict[str, Any], field: str) -> None:
    response = env.portal.post(f"{PORTAL}/uploads", json=_body(env.item_id, **changes))

    assert response.status_code == 422
    assert field in {error["field"] for error in response.json()["errors"]}
    assert _uploads(env.firm_id) == []


def _make_demo(firm_id: UUID) -> None:
    _set(
        firm_id,
        Firm,
        is_demo=True,
        plan_code="demo",
        demo_expires_at=datetime.now(UTC) + timedelta(hours=24),
    )


def test_demo_files_are_capped_at_5_mb(env: Env) -> None:
    _make_demo(env.firm_id)

    response = env.portal.post(
        f"{PORTAL}/uploads", json=_body(env.item_id, size_bytes=5 * 1024**2 + 1)
    )

    assert response.status_code == 422
    assert response.json()["errors"][0]["code"] == "file_too_large"


def test_a_demo_firm_gets_20_uploads(env: Env) -> None:
    _make_demo(env.firm_id)
    other_item = make_request_item(env.firm_id, env.request_id, 1)
    for _ in range(20):  # every upload started counts
        make_upload(env.firm_id, env.request_id, other_item, status="abandoned")

    response = env.portal.post(f"{PORTAL}/uploads", json=_body(env.item_id))

    assert (response.status_code, response.json()["code"]) == (402, "plan_limit_exceeded")


def test_a_full_store_refuses_new_uploads(env: Env) -> None:
    _set(env.firm_id, Firm, storage_bytes_used=1024**3 - len(PDF) + 1)  # trial: 1 GB

    response = env.portal.post(f"{PORTAL}/uploads", json=_body(env.item_id))

    assert (response.status_code, response.json()["code"]) == (402, "plan_limit_exceeded")


def test_a_complete_request_takes_no_upload(env: Env) -> None:
    _set(env.firm_id, DocumentRequest, status="complete", completed_at=datetime.now(UTC))

    response = env.portal.post(f"{PORTAL}/uploads", json=_body(env.item_id))

    assert (response.status_code, response.json()["code"]) == (409, "request_closed")


def test_a_cancelled_request_ends_the_session(env: Env) -> None:
    _set(env.firm_id, DocumentRequest, status="cancelled", cancelled_at=datetime.now(UTC))

    response = env.portal.post(f"{PORTAL}/uploads", json=_body(env.item_id))

    assert (response.status_code, response.json()["code"]) == (401, "unauthenticated")


def test_presigns_are_rate_limited_per_link(env: Env) -> None:
    """A new session on the same link does not reset the budget (security review M1)."""
    _set(env.firm_id, RequestItem, allow_multiple=True)
    for _ in range(20):  # MAX_UPLOADS_PER_ITEM live uploads
        env.start()
    _set(env.firm_id, Upload, status="abandoned")
    for _ in range(10):
        env.start()

    again = _browser(env.app, env.firm_id, env.request_id, link_id=env.link_id)
    refused = again.post(f"{PORTAL}/uploads", json=_body(env.item_id))

    assert (refused.status_code, refused.json()["code"]) == (429, "rate_limited")


def test_an_item_takes_at_most_20_live_files(env: Env) -> None:
    _set(env.firm_id, RequestItem, allow_multiple=True)
    for _ in range(20):
        env.start()

    response = env.portal.post(f"{PORTAL}/uploads", json=_body(env.item_id))

    assert (response.status_code, response.json()["code"]) == (409, "item_upload_limit")


# --- POST /portal/uploads/{id}/complete --------------------------------------------------------


def test_complete_copies_the_checked_file_and_queues_the_scan(env: Env) -> None:
    upload_id = env.start()
    env.put(upload_id)

    response = env.complete(upload_id)

    assert (response.status_code, response.json()) == (202, {"state": "checking"})
    upload = _upload(env.firm_id, upload_id)
    assert upload.status == "scanning"
    assert upload.completed_at is not None
    assert env.storage.objects[upload.object_key].data == PDF
    assert staging_key(upload.object_key) not in env.storage.objects
    assert _used(env.firm_id) == len(PDF)
    assert env.scans == [(env.firm_id, UUID(upload_id))]
    assert _actions(env.firm_id) == ["upload.completed"]


def test_complete_before_the_file_arrives_can_be_retried(env: Env) -> None:
    upload_id = env.start()

    early = env.complete(upload_id)

    assert (early.status_code, early.json()["code"]) == (409, "upload_not_received")
    upload = _upload(env.firm_id, upload_id)
    assert (upload.status, upload.completed_at) == ("pending_upload", None)
    env.put(upload_id)
    assert env.complete(upload_id).status_code == 202


@pytest.mark.parametrize(
    ("data", "content_type"),
    [(PDF + b"more", "application/pdf"), (PDF, "image/png"), (PDF, None)],
    ids=["bigger", "other type", "no type"],
)
def test_a_file_unlike_the_declared_one_is_rejected_and_removed(
    env: Env, data: bytes, content_type: str | None
) -> None:
    upload_id = env.start()
    env.put(upload_id, data, content_type)

    response = env.complete(upload_id)

    assert (response.status_code, response.json()) == (202, {"state": "file_rejected"})
    assert _upload(env.firm_id, upload_id).status == "rejected_type"
    assert env.storage.objects == {}
    assert (_used(env.firm_id), env.scans) == (0, [])


@pytest.mark.parametrize(
    "error",
    [ObjectChangedError("re-PUT since the HEAD"), ObjectNotFoundError("removed since the HEAD")],
    ids=["swapped", "removed"],
)
def test_a_file_changed_during_the_check_is_rejected(
    env: Env, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    upload_id = env.start()
    env.put(upload_id)

    def swapped(*_args: object) -> None:
        raise error

    monkeypatch.setattr(env.storage, "copy", swapped)

    response = env.complete(upload_id)

    assert response.json() == {"state": "file_rejected"}
    assert _upload(env.firm_id, upload_id).status == "rejected_type"
    assert (env.storage.objects, env.scans) == ({}, [])


def test_storage_down_at_the_check_leaves_the_upload_to_retry(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload_id = env.start()

    def down(_key: str) -> None:
        raise StorageError("unreachable")

    monkeypatch.setattr(env.storage, "head", down)

    response = env.complete(upload_id)

    assert (response.status_code, response.json()["code"]) == (503, "upstream_unavailable")
    assert _upload(env.firm_id, upload_id).completed_at is None


def test_an_upload_completes_once(env: Env) -> None:
    upload_id = env.start()
    env.put(upload_id)
    env.complete(upload_id)
    env.put(upload_id, b"a different file")

    again = env.complete(upload_id)

    assert (again.status_code, again.json()["code"]) == (409, "upload_not_pending")
    assert env.storage.objects[_upload(env.firm_id, upload_id).object_key].data == PDF
    assert len(env.scans) == 1


def test_the_store_filling_up_meanwhile_abandons_the_upload(env: Env) -> None:
    upload_id = env.start()
    env.put(upload_id)
    _set(env.firm_id, Firm, storage_bytes_used=1024**3)

    response = env.complete(upload_id)

    assert (response.status_code, response.json()["code"]) == (402, "plan_limit_exceeded")
    assert _upload(env.firm_id, upload_id).status == "abandoned"
    assert (env.storage.objects, env.scans) == ({}, [])
    assert _used(env.firm_id) == 1024**3


def test_only_the_sessions_own_link_reaches_an_upload(env: Env) -> None:
    upload_id = env.start()
    _set(env.firm_id, PortalLink, revoked_at=datetime.now(UTC))  # rotated
    newer_link = make_portal_link(env.firm_id, env.request_id)
    newer = _browser(env.app, env.firm_id, env.request_id, link_id=newer_link)
    preview = env.preview()

    for method, path in (
        ("POST", f"/uploads/{upload_id}/complete"),
        ("DELETE", f"/uploads/{upload_id}"),
    ):
        assert newer.request(method, f"{PORTAL}{path}").status_code == 404
        assert preview.request(method, f"{PORTAL}{path}").json()["code"] == "preview_read_only"
    assert newer.post(f"{PORTAL}/uploads/{uuid4()}/complete").status_code == 404


# --- DELETE /portal/uploads/{id} ----------------------------------------------------------------


def _clean_upload(env: Env) -> str:
    upload_id = env.start()
    env.put(upload_id)
    assert env.complete(upload_id).status_code == 202
    _set(env.firm_id, Upload, status="clean")  # what the scan (T4.6) does
    _set(env.firm_id, RequestItem, status="received")
    return upload_id


def test_deleting_the_only_file_frees_storage_and_reopens_the_item(env: Env) -> None:
    upload_id = _clean_upload(env)

    response = env.portal.delete(f"{PORTAL}/uploads/{upload_id}")

    assert response.status_code == 204
    upload = _upload(env.firm_id, upload_id)
    assert (upload.status, upload.deleted_at is not None) == ("deleted", True)
    assert env.storage.objects == {}
    assert _used(env.firm_id) == 0
    assert _item(env.firm_id, env.item_id).status == "missing"
    assert _actions(env.firm_id)[-1] == "upload.deleted"
    assert env.portal.delete(f"{PORTAL}/uploads/{upload_id}").status_code == 404


def test_an_accepted_items_file_stays(env: Env) -> None:
    upload_id = _clean_upload(env)
    _set(env.firm_id, RequestItem, status="accepted")

    response = env.portal.delete(f"{PORTAL}/uploads/{upload_id}")

    assert (response.status_code, response.json()["code"]) == (409, "item_closed")
    assert _upload(env.firm_id, upload_id).status == "clean"


def _reject(env: Env, note: str = "That is last year's") -> None:
    """What a staff rejection leaves on the item."""
    now = datetime.now(UTC)
    _set(env.firm_id, RequestItem, status="rejected", status_note=note, reviewed_at=now)


def _scanned(env: Env, upload_id: str) -> None:
    scanning.scan(env.firm_id, UUID(upload_id))


def _sent(env: Env) -> str:
    upload_id = env.start()
    env.put(upload_id)
    assert env.complete(upload_id).status_code == 202
    _scanned(env, upload_id)
    return upload_id


def test_deleting_the_replacement_rejects_the_item_again_with_its_note(env: Env) -> None:
    _sent(env)
    _reject(env)
    replacement = _sent(env)
    assert _item(env.firm_id, env.item_id).status == "received"

    assert env.portal.delete(f"{PORTAL}/uploads/{replacement}").status_code == 204

    shown = env.portal.get(f"{PORTAL}/request").json()["items"][0]
    assert (shown["status"], shown["status_note"]) == ("rejected", "That is last year's")


def test_deleting_the_rejected_file_keeps_the_replacement_received(env: Env) -> None:
    rejected = _sent(env)
    _reject(env)
    _sent(env)

    assert env.portal.delete(f"{PORTAL}/uploads/{rejected}").status_code == 204

    assert _item(env.firm_id, env.item_id).status == "received"


def test_the_kept_note_is_not_shown_to_the_client_of_a_received_item(env: Env) -> None:
    _sent(env)
    _reject(env)
    _sent(env)

    shown = env.portal.get(f"{PORTAL}/request").json()["items"][0]

    assert (shown["status"], shown["status_note"]) == ("received", None)


def test_only_files_the_client_can_remove_are_removable(env: Env) -> None:
    def removable(browser: TestClient) -> list[bool]:
        item = browser.get(f"{PORTAL}/request").json()["items"][0]
        return [upload["removable"] for upload in item["uploads"]]

    _sent(env)
    assert removable(env.portal) == [True]
    assert removable(env.preview()) == [False]
    _set(env.firm_id, RequestItem, status="accepted")
    assert removable(env.portal) == [False]
    _set(env.firm_id, RequestItem, status="received")
    _set(env.firm_id, PortalLink, revoked_at=datetime.now(UTC))  # rotated
    newer_link = make_portal_link(env.firm_id, env.request_id)
    newer = _browser(env.app, env.firm_id, env.request_id, link_id=newer_link)
    assert removable(newer) == [False]


def test_a_preview_never_offers_to_remove_a_file_without_a_link(env: Env) -> None:
    make_upload(env.firm_id, env.request_id, env.item_id, uploaded_by_kind="seed", status="clean")

    item = env.preview().get(f"{PORTAL}/request").json()["items"][0]

    assert [upload["removable"] for upload in item["uploads"]] == [False]


def test_client_actions_are_audited_with_their_link_and_visit(env: Env) -> None:
    upload_id = _sent(env)
    env.portal.delete(f"{PORTAL}/uploads/{upload_id}")
    env.portal.post(f"{PORTAL}/items/{env.item_id}/not-applicable", json={"note": "None"})

    with tenant_session(env.firm_id) as db:
        visit_id = db.execute(select(PortalSession.id)).scalar_one()
        events = {
            event.action: event.metadata_
            for event in db.scalars(select(AuditEvent).where(AuditEvent.actor_kind == "client"))
        }
    assert set(events) == {"upload.completed", "upload.deleted", "item.na_proposed"}
    for metadata in events.values():
        assert metadata["request_id"] == str(env.request_id)
        assert metadata["link_id"] == str(env.link_id)
        assert metadata["visit_id"] == str(visit_id)


def test_client_actions_are_audited_with_ip_and_browser(env: Env) -> None:
    upload_id = env.start()
    portal = resolve(env.portal.cookies["cf_portal"])
    assert portal is not None

    uploads_service.delete(portal, UUID(upload_id), RequestMeta("203.0.113.9", "Firefox"))

    with tenant_session(env.firm_id) as db:
        event = db.scalars(select(AuditEvent)).one()
    assert (str(event.ip), event.user_agent) == ("203.0.113.9", "Firefox")


def test_deleting_an_unfinished_upload_frees_nothing(env: Env) -> None:
    _set(env.firm_id, Firm, storage_bytes_used=500)
    upload_id = env.start()

    assert env.portal.delete(f"{PORTAL}/uploads/{upload_id}").status_code == 204

    assert _used(env.firm_id) == 500


# --- POST /portal/items/{id}/not-applicable ----------------------------------------------------


def test_the_client_proposes_not_applicable_with_a_note(env: Env) -> None:
    response = env.portal.post(
        f"{PORTAL}/items/{env.item_id}/not-applicable",
        json={"note": "  No payroll this quarter "},
    )

    assert response.status_code == 200
    (item,) = response.json()["items"]
    assert (item["status"], item["status_note"]) == ("na_proposed", "No payroll this quarter")
    assert response.json()["request"]["status"] == "in_progress"
    with tenant_session(env.firm_id) as db:
        (event,) = db.scalars(select(AuditEvent))
    assert event.action == "item.na_proposed"
    assert event.metadata_["from"] == "missing"
    assert "No payroll" not in str(event.metadata_)


@pytest.mark.parametrize(
    ("note", "code"),
    [("   ", "note_required"), ("see evil.example.com", "value_error")],
)
def test_the_note_is_required_and_has_no_links(env: Env, note: str, code: str) -> None:
    response = env.portal.post(f"{PORTAL}/items/{env.item_id}/not-applicable", json={"note": note})

    assert response.status_code == 422
    assert response.json()["errors"][0]["code"] == code


def test_only_missing_or_rejected_items_can_be_proposed(env: Env) -> None:
    _set(env.firm_id, RequestItem, status="accepted")
    path = f"{PORTAL}/items/{env.item_id}/not-applicable"

    refused = env.portal.post(path, json={"note": "None"})
    preview = env.preview().post(path, json={"note": "None"})

    assert (refused.status_code, refused.json()["code"]) == (409, "invalid_item_transition")
    assert preview.json()["code"] == "preview_read_only"


# --- races and failures around `/complete` (code and security reviews) --------------------------


def test_an_item_closed_after_the_presign_takes_no_file(env: Env) -> None:
    upload_id = env.start()
    env.put(upload_id)
    _set(env.firm_id, RequestItem, status="accepted")

    response = env.complete(upload_id)

    assert (response.status_code, response.json()["code"]) == (409, "item_closed")
    upload = _upload(env.firm_id, upload_id)
    assert (upload.status, upload.completed_at) == ("pending_upload", None)
    assert upload.object_key not in env.storage.objects  # never copied


@pytest.mark.parametrize(
    ("model", "values", "code"),
    [
        (RequestItem, {"status": "accepted"}, "item_closed"),
        (
            DocumentRequest,
            {"status": "complete", "completed_at": datetime.now(UTC)},
            "request_closed",
        ),
        (PortalLink, {"revoked_at": datetime.now(UTC)}, "unauthenticated"),
    ],
    ids=["item accepted", "request complete", "link replaced"],
)
def test_closing_while_the_file_is_copied_abandons_it(
    env: Env, monkeypatch: pytest.MonkeyPatch, model: Any, values: dict[str, Any], code: str
) -> None:
    upload_id = env.start()
    env.put(upload_id)
    copy = env.storage.copy

    def copy_then_close(*args: str) -> None:
        copy(*args)
        _set(env.firm_id, model, **values)

    monkeypatch.setattr(env.storage, "copy", copy_then_close)

    response = env.complete(upload_id)

    expected = 401 if code == "unauthenticated" else 409
    assert (response.status_code, response.json()["code"]) == (expected, code)
    assert _upload(env.firm_id, upload_id).status == "abandoned"
    assert (env.storage.objects, env.scans, _used(env.firm_id)) == ({}, [], 0)


def test_a_delete_racing_the_copy_leaves_no_object(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload_id = env.start()
    env.put(upload_id)
    copy = env.storage.copy

    def copy_then_delete(*args: str) -> None:
        copy(*args)
        _set(env.firm_id, Upload, status="deleted", deleted_at=datetime.now(UTC))

    monkeypatch.setattr(env.storage, "copy", copy_then_delete)

    response = env.complete(upload_id)

    assert (response.status_code, response.json()["code"]) == (409, "upload_not_pending")
    assert (env.storage.objects, env.scans, _used(env.firm_id)) == ({}, [], 0)


@pytest.mark.parametrize("change", [{"revoked_at": True}, {"expires_at": True}])
def test_a_link_that_ended_after_the_session_check_writes_nothing(
    env: Env, change: dict[str, bool]
) -> None:
    upload_id = env.start()
    env.put(upload_id)
    portal = resolve(env.portal.cookies["cf_portal"])
    assert portal is not None
    ended = datetime.now(UTC) - timedelta(minutes=1)
    _set(env.firm_id, PortalLink, **dict.fromkeys(change, ended))
    meta = RequestMeta()

    for write in (
        lambda: uploads_service.presign(portal, env.item_id, "a.pdf", "application/pdf", 10),
        lambda: uploads_service.complete(portal, UUID(upload_id), meta),
        lambda: uploads_service.delete(portal, UUID(upload_id), meta),
        lambda: propose_not_applicable(portal, env.item_id, "None", meta),
    ):
        with pytest.raises(PortalSessionError):
            write()

    upload = _upload(env.firm_id, upload_id)
    assert (upload.status, upload.completed_at) == ("pending_upload", None)
    assert len(_uploads(env.firm_id)) == 1
    assert _item(env.firm_id, env.item_id).status == "missing"


def test_completions_are_rate_limited_per_link(env: Env) -> None:
    for _ in range(60):
        assert env.complete(str(uuid4())).status_code == 404

    limited = env.complete(str(uuid4()))
    again = _browser(env.app, env.firm_id, env.request_id, link_id=env.link_id)

    assert (limited.status_code, limited.json()["code"]) == (429, "rate_limited")
    assert again.post(f"{PORTAL}/uploads/{uuid4()}/complete").status_code == 429


def test_completions_stop_when_the_limiter_is_down(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload_id = env.start()
    env.put(upload_id)

    def down() -> None:
        raise redis.ConnectionError

    monkeypatch.setattr("app.core.ratelimit.get_valkey", down)

    assert env.complete(upload_id).status_code == 503
    assert _upload(env.firm_id, upload_id).completed_at is None


def test_a_file_being_completed_shows_as_checking(env: Env) -> None:
    env.start()
    _set(env.firm_id, Upload, completed_at=datetime.now(UTC))  # a `/complete` in flight

    item = env.portal.get(f"{PORTAL}/request").json()["items"][0]

    assert [(u["state"], u["removable"]) for u in item["uploads"]] == [("checking", False)]


def test_a_completion_that_crashed_does_not_show_as_checking(env: Env) -> None:
    env.start()
    _set(env.firm_id, Upload, completed_at=datetime.now(UTC) - timedelta(minutes=6))

    item = env.portal.get(f"{PORTAL}/request").json()["items"][0]

    assert [upload["state"] for upload in item["uploads"]] == ["uploading"]


def test_an_upload_being_completed_cannot_be_deleted(env: Env) -> None:
    upload_id = env.start()
    _set(env.firm_id, Upload, completed_at=datetime.now(UTC))  # a `/complete` in flight

    response = env.portal.delete(f"{PORTAL}/uploads/{upload_id}")

    assert (response.status_code, response.json()["code"]) == (409, "upload_completing")
    assert _upload(env.firm_id, upload_id).status == "pending_upload"


def test_storage_down_at_the_copy_leaves_the_upload_to_retry(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload_id = env.start()
    env.put(upload_id)
    copy = env.storage.copy

    def down(*_args: str) -> None:
        raise StorageError("timeout")

    monkeypatch.setattr(env.storage, "copy", down)

    response = env.complete(upload_id)

    assert (response.status_code, response.json()["code"]) == (503, "upstream_unavailable")
    upload = _upload(env.firm_id, upload_id)
    assert (upload.status, upload.completed_at) == ("pending_upload", None)
    assert list(env.storage.objects) == [staging_key(upload.object_key)]
    monkeypatch.setattr(env.storage, "copy", copy)
    assert env.complete(upload_id).json() == {"state": "checking"}


def test_an_unexpected_error_after_the_claim_undoes_it(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload_id = env.start()
    env.put(upload_id)
    copy = env.storage.copy

    def copy_then_fail(*args: str) -> None:
        copy(*args)
        raise RuntimeError("a bug")

    monkeypatch.setattr(env.storage, "copy", copy_then_fail)

    response = env.complete(upload_id)

    assert (response.status_code, response.json()["code"]) == (500, "internal_error")
    upload = _upload(env.firm_id, upload_id)
    assert (upload.status, upload.completed_at) == ("pending_upload", None)
    assert upload.object_key not in env.storage.objects  # the copy that landed went


def test_a_scan_that_cannot_be_queued_still_completes(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(upload_tasks, "enqueue_scan", lambda *_args: False)
    upload_id = env.start()
    env.put(upload_id)

    response = env.complete(upload_id)

    assert response.json() == {"state": "checking"}
    assert _upload(env.firm_id, upload_id).status == "scanning"  # re-queued by T4.6's sweep


def test_recent_presigns_reserve_storage(env: Env) -> None:
    """Staged files are not counted yet, but their presigns hold room (security review M1)."""
    _set(env.firm_id, RequestItem, allow_multiple=True)
    _set(env.firm_id, Firm, storage_bytes_used=1024**3 - 2 * len(PDF) + 1)
    first = env.start()
    env.portal.delete(f"{PORTAL}/uploads/{first}")  # its URL still works for a few minutes

    refused = env.portal.post(f"{PORTAL}/uploads", json=_body(env.item_id))

    assert (refused.status_code, refused.json()["code"]) == (402, "plan_limit_exceeded")
