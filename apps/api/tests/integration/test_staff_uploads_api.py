"""Staff file actions (docs/api.md "Uploads and review", FR-UPL-03/04): download URL, move,
delete, and the uploads list of the request detail. Real database (app role, RLS)."""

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
from app.core.errors import ForbiddenError
from app.core.plans import DOWNLOAD_RATE
from app.core.request_context import RequestMeta
from app.core.security import hash_token
from app.integrations.storage import get_storage
from app.integrations.storage.base import staging_key
from app.integrations.storage.fake import FakeStorage
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.auth.sessions import StaffContext
from app.modules.firms.models import Firm, Membership
from app.modules.portal.sessions import PortalContext
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.uploads import service as upload_service
from app.modules.uploads import staff as staff_uploads
from app.modules.uploads.models import Upload, object_key
from app.modules.uploads.service import UploadMovedError
from app.workers.tasks import classification as classification_tasks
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
PDF = b"%PDF-1.7 synthetic test document"


@dataclass(frozen=True)
class Env:
    firm_id: UUID
    request_id: UUID
    staff: TestClient
    storage: FakeStorage

    def item(self, position: int, **overrides: Any) -> UUID:
        return make_request_item(self.firm_id, self.request_id, position, **overrides)

    def clean(self, item_id: UUID | None, **overrides: Any) -> UUID:
        """A scanned clean PDF, stored and counted in the firm's storage."""
        upload_id = uuid4()
        values = {
            "status": "clean",
            "size_bytes": len(PDF),
            "completed_at": datetime.now(UTC),
            "scanned_at": datetime.now(UTC),
            "detected_content_type": "application/pdf",
            "original_filename": "bank statement.html",
            "page_count": 2,
        }
        row = values | overrides
        make_upload(self.firm_id, self.request_id, item_id, id=upload_id, **row)
        key = object_key(self.firm_id, self.request_id, upload_id)
        self.storage.put(key, PDF, "application/pdf")
        if row["status"] in {"scanning", "clean"}:  # COUNTED_UPLOADS
            _add_storage(self.firm_id, len(PDF))
        return upload_id


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    get_settings.cache_clear()
    return create_app()


@pytest.fixture
def env(app: FastAPI) -> Env:
    firm_id = make_firm()
    staff_id = make_staff(firm_id, "staff")
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, staff_id, token_hash=hash_token(token), mfa_verified=True)
    browser = csrf_browser(app)
    browser.cookies.set("cf_session", token)
    request_id = make_request(firm_id, make_client(firm_id), staff_id, status="in_progress")
    storage = get_storage()
    assert isinstance(storage, FakeStorage)
    return Env(firm_id, request_id, browser, storage)


def _add_storage(firm_id: UUID, size: int) -> None:
    with tenant_session(firm_id) as db:
        db.execute(update(Firm).values(storage_bytes_used=Firm.storage_bytes_used + size))


def _used(firm_id: UUID) -> int:
    with tenant_session(firm_id) as db:
        return db.execute(select(Firm.storage_bytes_used)).scalar_one()


def _upload(firm_id: UUID, upload_id: UUID) -> Upload:
    with tenant_session(firm_id) as db:
        found = db.get(Upload, upload_id)
        assert found is not None
        db.expunge(found)
        return found


def _item_status(firm_id: UUID, item_id: UUID) -> str:
    with tenant_session(firm_id) as db:
        return db.execute(select(RequestItem.status).where(RequestItem.id == item_id)).scalar_one()


def _set_request(firm_id: UUID, **values: Any) -> None:
    with tenant_session(firm_id) as db:
        db.execute(update(DocumentRequest).values(**values))


def _audit(firm_id: UUID) -> list[tuple[str, dict[str, Any]]]:
    with tenant_session(firm_id) as db:
        rows = db.execute(
            select(AuditEvent.action, AuditEvent.metadata_).order_by(AuditEvent.id)
        ).all()
    return [(row.action, row.metadata_) for row in rows]


# --- download -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("route", "inline", "event"),
    [
        ("download-url", False, "document.downloaded"),
        ("preview-url", True, "document.previewed"),
    ],
)
def test_a_clean_file_gives_a_short_lived_url(
    env: Env, route: str, inline: bool, event: str
) -> None:
    upload_id = env.clean(env.item(0, status="received"))

    before = datetime.now(UTC)
    response = env.staff.get(f"{API}/uploads/{upload_id}/{route}")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    expires = datetime.fromisoformat(body["expires_at"])
    assert before + timedelta(seconds=59) <= expires <= datetime.now(UTC) + timedelta(seconds=61)
    signed = env.storage.presigned[-1]
    assert (signed.method, signed.key, signed.expires_seconds) == (
        "GET",
        object_key(env.firm_id, env.request_id, upload_id),
        60,
    )
    # The verified type sets the response type and the extension (security.md §5).
    assert (signed.content_type, signed.filename) == ("application/pdf", "bank statement.pdf")
    assert signed.inline is inline
    assert body["url"]
    assert _audit(env.firm_id) == [
        (event, {"request_id": str(env.request_id)})  # never the URL or name
    ]


@pytest.mark.parametrize("route", ["download-url", "preview-url"])
@pytest.mark.parametrize("status", ["pending_upload", "scanning", "infected", "rejected_type"])
def test_only_a_clean_file_can_be_read(env: Env, status: str, route: str) -> None:
    upload_id = make_upload(env.firm_id, env.request_id, env.item(0), status=status)
    presigned = len(env.storage.presigned)

    response = env.staff.get(f"{API}/uploads/{upload_id}/{route}")

    assert (response.status_code, response.json()["code"]) == (409, "upload_not_clean")
    assert len(env.storage.presigned) == presigned
    assert _audit(env.firm_id) == []


@pytest.mark.parametrize("status", ["deleted", "abandoned", None])
def test_a_gone_or_unknown_file_is_not_found(env: Env, status: str | None) -> None:
    upload_id = uuid4()
    if status is not None:
        extra = {"deleted_at": datetime.now(UTC)} if status == "deleted" else {}
        make_upload(env.firm_id, env.request_id, None, id=upload_id, status=status, **extra)

    download = env.staff.get(f"{API}/uploads/{upload_id}/download-url")
    preview = env.staff.get(f"{API}/uploads/{upload_id}/preview-url")
    move = env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(env.item(0))})
    delete = env.staff.delete(f"{API}/uploads/{upload_id}")

    assert {download.status_code, preview.status_code, move.status_code, delete.status_code} == {
        404
    }


@pytest.mark.parametrize("status", ["complete", "cancelled"])
def test_files_of_a_closed_request_can_still_be_downloaded(env: Env, status: str) -> None:
    upload_id = env.clean(env.item(0, status="accepted"))
    _set_request(env.firm_id, status=status)

    response = env.staff.get(f"{API}/uploads/{upload_id}/download-url")

    assert response.status_code == 200


def test_previews_and_downloads_share_one_rate_limit(env: Env) -> None:
    upload_id = env.clean(env.item(0, status="received"))
    limit = int(DOWNLOAD_RATE.split("/")[0])
    routes = ["download-url", "preview-url"]

    codes = [
        env.staff.get(f"{API}/uploads/{upload_id}/{routes[n % 2]}").status_code
        for n in range(limit + 1)
    ]

    assert codes == [200] * limit + [429]


# --- move ---------------------------------------------------------------------------------------


def test_moving_a_file_receives_the_target_and_reopens_the_source(env: Env) -> None:
    source, target = env.item(0, status="received"), env.item(1)
    upload_id = env.clean(source)

    response = env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(target)})

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    moved = next(u for u in response.json()["uploads"] if u["id"] == str(upload_id))
    assert moved["item_id"] == str(target)
    assert (_item_status(env.firm_id, source), _item_status(env.firm_id, target)) == (
        "missing",
        "received",
    )
    assert _audit(env.firm_id) == [
        (
            "upload.moved",
            {"request_id": str(env.request_id), "from": str(source), "to": str(target)},
        )
    ]


@pytest.mark.parametrize(
    ("target_type", "ai_enabled", "checks"),
    [("payslip", True, 1), ("bank_statement", True, 0), ("payslip", False, 0)],
)
def test_a_move_to_another_type_queues_an_ai_check(
    env: Env, monkeypatch: pytest.MonkeyPatch, target_type: str, ai_enabled: bool, checks: int
) -> None:
    queued: list[tuple[UUID, UUID]] = []
    monkeypatch.setattr(
        classification_tasks, "enqueue_validation", lambda *ids: queued.append(ids[:2]) or True
    )
    source = env.item(0, status="received", expected_doc_type="bank_statement")
    target = env.item(1, expected_doc_type=target_type)
    upload_id = env.clean(source)
    with tenant_session(env.firm_id) as db:
        db.execute(update(Firm).values(ai_enabled=ai_enabled))

    response = env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(target)})

    assert response.status_code == 200, response.text
    assert queued == [(env.firm_id, upload_id)] * checks


def test_a_source_with_another_clean_file_stays_received(env: Env) -> None:
    source, target = env.item(0, status="received"), env.item(1)
    upload_id = env.clean(source)
    env.clean(source)

    env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(target)})

    assert _item_status(env.firm_id, source) == "received"


def test_moving_to_a_rejected_item_receives_it_and_clears_the_note(env: Env) -> None:
    target = env.item(1, status="rejected", status_note="Blurry, please rescan")
    upload_id = env.clean(env.item(0, status="received"))

    env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(target)})

    with tenant_session(env.firm_id) as db:
        item = db.get(RequestItem, target)
        assert item is not None
        assert (item.status, item.status_note) == ("received", None)


def test_a_file_without_an_item_can_be_filed(env: Env) -> None:
    target = env.item(0)
    upload_id = env.clean(None)  # its item was removed

    response = env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(target)})

    assert response.status_code == 200
    assert _upload(env.firm_id, upload_id).item_id == target
    assert _item_status(env.firm_id, target) == "received"
    assert _audit(env.firm_id)[0][1]["from"] is None


def test_moving_to_the_same_item_changes_nothing(env: Env) -> None:
    item = env.item(0, status="received")
    upload_id = env.clean(item)

    response = env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(item)})

    assert response.status_code == 200
    assert _audit(env.firm_id) == []


@pytest.mark.parametrize(
    ("source_status", "target_status"),
    [("accepted", "missing"), ("received", "accepted"), ("received", "not_applicable")],
)
def test_an_accepted_or_closed_item_keeps_its_files(
    env: Env, source_status: str, target_status: str
) -> None:
    source, target = env.item(0, status=source_status), env.item(1, status=target_status)
    upload_id = env.clean(source)

    response = env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(target)})

    assert (response.status_code, response.json()["code"]) == (409, "item_closed")
    assert _upload(env.firm_id, upload_id).item_id == source


@pytest.mark.parametrize("status", ["scanning", "infected", "rejected_type", "pending_upload"])
def test_only_a_clean_file_can_be_moved(env: Env, status: str) -> None:
    source, target = env.item(0), env.item(1)
    upload_id = make_upload(env.firm_id, env.request_id, source, status=status)

    response = env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(target)})

    assert (response.status_code, response.json()["code"]) == (409, "upload_not_clean")


def test_a_single_file_target_with_a_file_is_refused(env: Env) -> None:
    target = env.item(1, status="received", allow_multiple=False)
    env.clean(target)
    upload_id = env.clean(env.item(0, status="received"))

    response = env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(target)})

    assert (response.status_code, response.json()["code"]) == (409, "item_has_upload")


def test_an_item_of_another_request_is_not_found(env: Env) -> None:
    other_request = make_request(
        env.firm_id,
        make_client(env.firm_id),
        make_staff(env.firm_id, "staff"),
        status="in_progress",
    )
    elsewhere = make_request_item(env.firm_id, other_request, 0)
    upload_id = env.clean(env.item(0, status="received"))

    foreign = env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(elsewhere)})
    missing = env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(uuid4())})

    assert (foreign.status_code, foreign.json()["code"]) == (404, "not_found")
    assert missing.status_code == 404
    assert _item_status(env.firm_id, elsewhere) == "missing"


@pytest.mark.parametrize("status", ["complete", "cancelled"])
def test_files_of_a_closed_request_cannot_be_moved_or_deleted(env: Env, status: str) -> None:
    source, target = env.item(0, status="received"), env.item(1)
    upload_id = env.clean(source)
    _set_request(env.firm_id, status=status)

    move = env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(target)})
    delete = env.staff.delete(f"{API}/uploads/{upload_id}")

    assert (move.json()["code"], delete.json()["code"]) == ("request_closed", "request_closed")
    assert _upload(env.firm_id, upload_id).status == "clean"


def test_move_rejects_unknown_fields(env: Env) -> None:
    upload_id = env.clean(env.item(0, status="received"))

    response = env.staff.patch(
        f"{API}/uploads/{upload_id}", json={"item_id": str(env.item(1)), "status": "clean"}
    )

    assert response.status_code == 422


# --- delete -------------------------------------------------------------------------------------


def test_deleting_a_file_frees_its_storage_and_reopens_its_item(env: Env) -> None:
    item = env.item(0, status="received")
    upload_id = env.clean(item)
    key = object_key(env.firm_id, env.request_id, upload_id)
    env.storage.put(staging_key(key), PDF, "application/pdf")  # a late re-PUT

    response = env.staff.delete(f"{API}/uploads/{upload_id}")

    assert response.status_code == 204
    upload = _upload(env.firm_id, upload_id)
    assert (upload.status, upload.deleted_at is not None) == ("deleted", True)
    assert _used(env.firm_id) == 0
    assert _item_status(env.firm_id, item) == "missing"
    assert key not in env.storage.objects
    assert staging_key(key) not in env.storage.objects
    assert _audit(env.firm_id) == [("upload.deleted", {"request_id": str(env.request_id)})]


def test_deleting_a_replacement_rejects_the_item_again(env: Env) -> None:
    rejected_at = datetime.now(UTC)
    item = env.item(0, status="received", status_note="Too blurry", reviewed_at=rejected_at)
    env.clean(item, scanned_at=rejected_at - timedelta(hours=1))
    replacement = env.clean(item, scanned_at=rejected_at + timedelta(hours=1))

    assert env.staff.delete(f"{API}/uploads/{replacement}").status_code == 204

    assert _item_status(env.firm_id, item) == "rejected"


def test_moving_a_replacement_away_rejects_the_item_again(env: Env) -> None:
    rejected_at = datetime.now(UTC)
    item = env.item(0, status="received", status_note="Too blurry", reviewed_at=rejected_at)
    env.clean(item, scanned_at=rejected_at - timedelta(hours=1))
    replacement = env.clean(item, scanned_at=rejected_at + timedelta(hours=1))

    body = {"item_id": str(env.item(1))}
    assert env.staff.patch(f"{API}/uploads/{replacement}", json=body).status_code == 200

    assert _item_status(env.firm_id, item) == "rejected"


def test_a_file_staff_filed_under_a_replaced_item_keeps_it_received(env: Env) -> None:
    """The filed file was scanned before the rejection, but staff chose it for this item."""
    rejected_at = datetime.now(UTC)
    item = env.item(
        0,
        status="received",
        status_note="Too blurry",
        reviewed_at=rejected_at,
        allow_multiple=True,
    )
    replacement = env.clean(item, scanned_at=rejected_at + timedelta(hours=1))
    filed = env.clean(env.item(1, status="received"), scanned_at=rejected_at - timedelta(hours=1))

    moved = env.staff.patch(f"{API}/uploads/{filed}", json={"item_id": str(item)})
    assert moved.status_code == 200
    assert env.staff.delete(f"{API}/uploads/{replacement}").status_code == 204

    assert _item_status(env.firm_id, item) == "received"


def test_a_file_being_completed_shows_as_scanning(env: Env) -> None:
    make_upload(env.firm_id, env.request_id, env.item(0), completed_at=datetime.now(UTC))

    detail = env.staff.get(f"{API}/requests/{env.request_id}").json()

    assert [upload["status"] for upload in detail["uploads"]] == ["scanning"]


@pytest.mark.parametrize("status", ["infected", "rejected_type", "pending_upload"])
def test_an_uncounted_file_is_deleted_without_touching_the_counter(env: Env, status: str) -> None:
    _add_storage(env.firm_id, 5000)
    upload_id = make_upload(env.firm_id, env.request_id, env.item(0), status=status)

    response = env.staff.delete(f"{API}/uploads/{upload_id}")

    assert response.status_code == 204
    assert _used(env.firm_id) == 5000


def test_a_file_being_scanned_can_be_deleted(env: Env) -> None:
    upload_id = env.clean(env.item(0), status="scanning", scanned_at=None)

    response = env.staff.delete(f"{API}/uploads/{upload_id}")

    assert response.status_code == 204
    assert _used(env.firm_id) == 0  # it was counted at `/complete`


def test_a_file_of_an_accepted_item_cannot_be_deleted(env: Env) -> None:
    item = env.item(0, status="accepted")
    upload_id = env.clean(item)

    response = env.staff.delete(f"{API}/uploads/{upload_id}")

    assert (response.status_code, response.json()["code"]) == (409, "item_closed")
    assert _upload(env.firm_id, upload_id).status == "clean"
    assert _used(env.firm_id) == len(PDF)


def test_a_file_being_completed_cannot_be_deleted(env: Env) -> None:
    upload_id = make_upload(
        env.firm_id,
        env.request_id,
        env.item(0),
        status="pending_upload",
        completed_at=datetime.now(UTC),
    )

    response = env.staff.delete(f"{API}/uploads/{upload_id}")

    assert (response.status_code, response.json()["code"]) == (409, "upload_completing")


def test_deleting_the_last_file_moves_the_request_back(env: Env) -> None:
    """A request whose only received item loses its file has nothing received any more."""
    item = env.item(0, status="received")
    upload_id = env.clean(item)

    env.staff.delete(f"{API}/uploads/{upload_id}")

    with tenant_session(env.firm_id) as db:
        status = db.execute(select(DocumentRequest.status)).scalar_one()
    assert status == "in_progress"  # once sent, a request never goes back to `sent`


# --- the request detail -------------------------------------------------------------------------


def test_the_request_detail_lists_its_live_files_oldest_first(env: Env) -> None:
    item = env.item(0, status="received")
    first = env.clean(item, created_at=datetime.now(UTC) - timedelta(minutes=5))
    infected = make_upload(
        env.firm_id, env.request_id, item, status="infected", scan_result="FOUND Eicar"
    )
    make_upload(env.firm_id, env.request_id, item, status="deleted", deleted_at=datetime.now(UTC))
    make_upload(env.firm_id, env.request_id, item, status="abandoned")

    response = env.staff.get(f"{API}/requests/{env.request_id}")

    assert response.status_code == 200
    uploads = response.json()["uploads"]
    assert [u["id"] for u in uploads] == [str(first), str(infected)]
    assert uploads[0] == {
        "id": str(first),
        "item_id": str(item),
        "filename": "bank statement.html",
        "status": "clean",
        "content_type": "application/pdf",
        "size_bytes": len(PDF),
        "page_count": 2,
        "uploaded_by_kind": "client",
        "created_at": uploads[0]["created_at"],
        "scanned_at": uploads[0]["scanned_at"],
        "ai_check": None,
    }


# --- races and authorisation --------------------------------------------------------------------


def _moved_after_read(monkeypatch: pytest.MonkeyPatch, module: Any, name: str, env: Env) -> None:
    """Wrap `module.name` (the unlocked read) so the upload moves to a new item, committed by
    another transaction, just after it ran: what a concurrent staff move looks like."""
    elsewhere = env.item(5)
    original = getattr(module, name)

    def read_then_move(*args: Any) -> Any:
        found = original(*args)
        with tenant_session(env.firm_id) as other:
            other.execute(update(Upload).values(item_id=elsewhere))
        return found

    monkeypatch.setattr(module, name, read_then_move)


@pytest.mark.parametrize("action", ["move", "delete"])
def test_a_file_moved_meanwhile_is_refused(
    env: Env, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    source, target = env.item(0, status="received"), env.item(1)
    upload_id = env.clean(source)
    _moved_after_read(monkeypatch, staff_uploads, "_find", env)

    if action == "move":
        response = env.staff.patch(f"{API}/uploads/{upload_id}", json={"item_id": str(target)})
    else:
        response = env.staff.delete(f"{API}/uploads/{upload_id}")

    assert (response.status_code, response.json()["code"]) == (409, "upload_moved")
    # The test database runs every session as a savepoint of one connection, so the refused
    # call's rollback also undoes the simulated move: the file is back where it was.
    upload = _upload(env.firm_id, upload_id)
    assert (upload.status, upload.item_id) == ("clean", source)


def test_a_client_delete_after_a_staff_move_is_refused(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The client's unlocked read saw the old (open) item; staff then moved the file to an item
    they accept. The delete must not remove the accepted item's file (owner 2026-12-17)."""
    link_id = make_portal_link(env.firm_id, env.request_id)
    source = env.item(0, status="received")
    upload_id = env.clean(source, link_id=link_id)
    with tenant_session(env.firm_id) as db:
        client_id = db.execute(select(DocumentRequest.client_id)).scalar_one()
    portal = PortalContext(uuid4(), env.firm_id, env.request_id, link_id, client_id)
    _moved_after_read(monkeypatch, upload_service, "_find_item_id", env)

    with pytest.raises(UploadMovedError):
        upload_service.delete(portal, upload_id, RequestMeta())

    assert _upload(env.firm_id, upload_id).status == "clean"  # nothing deleted


def test_a_member_removed_after_the_session_check_cannot_move_or_delete(env: Env) -> None:
    """The session check ran in an earlier transaction (a removed member's next request gets
    401 there); the membership is re-checked under its lock."""
    upload_id, target = env.clean(env.item(0, status="received")), env.item(1)
    with tenant_session(env.firm_id) as db:
        user_id = db.execute(select(Membership.user_id)).scalar_one()
        db.execute(delete(Membership))
    staff = StaffContext(uuid4(), user_id, env.firm_id, "staff", mfa_verified=True)
    meta = RequestMeta(ip=None, user_agent=None)

    with pytest.raises(ForbiddenError):
        staff_uploads.move(staff, upload_id, target, meta)
    with pytest.raises(ForbiddenError):
        staff_uploads.delete(staff, upload_id, meta)
    assert _upload(env.firm_id, upload_id).status == "clean"
