"""Staff file actions on a request's uploads (FR-UPL-03/04, docs/security.md §5). Never
imports FastAPI.

- `download_url`: a 60 s presigned GET of a `clean` file, as an attachment; audited.
- `preview_url`: the same, shown in the browser instead of saved (D-39); audited.
- `move`: a `clean` file to another item of the same request; the target item is received,
  the old one goes back to `missing` (or `rejected`) if no file answers it any more.
- `delete`: marks the upload `deleted`, frees its counted size, reopens an emptied item, then
  deletes its objects.

Files of an accepted item are neither moved nor deleted (`409 item_closed`): staff reject or
reopen the item first, so an accepted item always keeps its file (owner 2026-12-17).

Lock order (docs/database.md): (firms, delete only) -> memberships -> document_requests ->
request_items -> uploads, the same as item reviews and the portal's delete. Keys and URLs are
never logged.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import tenant_session
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UpstreamUnavailableError
from app.core.plans import DEMO_MAX_AI_CHECKS
from app.core.request_context import RequestMeta
from app.integrations.storage import get_storage
from app.integrations.storage.base import staging_key
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.auth.sessions import StaffContext
from app.modules.classification.models import Classification
from app.modules.classification.queueing import (
    ai_checks_on,
    queue_automatic_check,
    queue_recheck,
)
from app.modules.dashboard.cache import invalidates_summary
from app.modules.firms.models import Firm
from app.modules.notifications.service import notify_if_completed
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.requests.schemas import RequestDetail
from app.modules.requests.service import load_request, lock_member, to_detail
from app.modules.requests.status import CLOSED_STATUSES, RequestClosedError, recompute_status
from app.modules.uploads.models import Upload
from app.modules.uploads.scanning import RECEIVABLE_ITEMS
from app.modules.uploads.service import (
    ItemClosedError,
    UploadCompletingError,
    UploadMovedError,
    check_item_takes_upload,
    delete_quietly,
    lock_firm,
    release_storage,
    reopen_if_unanswered,
)

DOWNLOAD_LIFETIME = timedelta(seconds=60)


class UploadNotCleanError(ConflictError):
    code = "upload_not_clean"
    default_detail = "Only files that passed the malware scan can be opened, downloaded or moved."


class AiChecksOffError(ConflictError):
    code = "ai_checks_off"
    default_detail = "Automatic checks are turned off in Settings."


class DemoChecksUsedError(ConflictError):
    code = "demo_ai_limit"
    default_detail = f"A demo includes {DEMO_MAX_AI_CHECKS} automatic checks, and they are used up."


@dataclass(frozen=True)
class DownloadUrl:
    url: str
    expires_at: datetime


# --- download ---------------------------------------------------------------------------------


def download_url(staff: StaffContext, upload_id: UUID, request_meta: RequestMeta) -> DownloadUrl:
    """FR-UPL-04: only a `clean` file, never cached, every download audited (not the URL)."""
    return _read_url(staff, upload_id, request_meta, AuditAction.DOCUMENT_DOWNLOADED)


def preview_url(staff: StaffContext, upload_id: UUID, request_meta: RequestMeta) -> DownloadUrl:
    """D-39: the download's rules, with `inline` so a PDF or image opens in the page."""
    return _read_url(staff, upload_id, request_meta, AuditAction.DOCUMENT_PREVIEWED)


def _read_url(
    staff: StaffContext,
    upload_id: UUID,
    request_meta: RequestMeta,
    action: Literal[AuditAction.DOCUMENT_DOWNLOADED, AuditAction.DOCUMENT_PREVIEWED],
) -> DownloadUrl:
    storage = get_storage()
    sign = (
        storage.presign_preview if action is AuditAction.DOCUMENT_PREVIEWED else storage.presign_get
    )
    with tenant_session(staff.firm_id) as db:
        upload = _find(db, staff.firm_id, upload_id)
        if upload.status != "clean":
            raise UploadNotCleanError
        verified_type = upload.detected_content_type or upload.declared_content_type
        signed_at = datetime.now(UTC)  # before signing: never later than the URL's own expiry
        url = sign(upload.object_key, upload.original_filename, verified_type, DOWNLOAD_LIFETIME)
        _audit(db, staff, action, upload, request_meta)
    return DownloadUrl(url, signed_at + DOWNLOAD_LIFETIME)


# --- move ---------------------------------------------------------------------------------------


@invalidates_summary
def move(
    staff: StaffContext, upload_id: UUID, item_id: UUID, request_meta: RequestMeta
) -> RequestDetail:
    """A clean file to another item of its request (`404` for any other item). An item of another
    type makes the AI result out of date (D-47): the file is checked again."""
    with tenant_session(staff.firm_id) as db:
        found = _find(db, staff.firm_id, upload_id)  # unlocked: ids for the lock order
        # Kept apart: `_locked_upload` refreshes this same identity-mapped object.
        request_id, source_id = found.request_id, found.item_id
        request = _open_request(db, staff, request_id)
        items = _lock_items(db, request, {source_id, item_id} - {None})
        if item_id not in items:
            raise NotFoundError
        upload = _locked_upload(db, staff.firm_id, upload_id, request_id)
        if upload.status != "clean":
            raise UploadNotCleanError
        if upload.item_id != source_id:  # moved meanwhile: the locks taken are not its own
            raise UploadMovedError
        if upload.item_id == item_id:
            return to_detail(db, request)
        source = items.get(source_id) if source_id is not None else None
        target = items[item_id]
        if source is not None and source.status == "accepted":
            raise ItemClosedError
        check_item_takes_upload(db, target)
        upload.item_id = item_id
        db.flush()
        if target.status in RECEIVABLE_ITEMS:  # as the scan does for a new clean file
            target.status = "received"
        if target.status == "received":
            target.status_note = None  # filed by staff: an earlier rejection is settled
        if source is not None:
            reopen_if_unanswered(db, source)
        _audit(
            db,
            staff,
            AuditAction.UPLOAD_MOVED,
            upload,
            request_meta,
            moved={"from": str(source_id) if source_id else None, "to": str(item_id)},
        )
        same_type = source is not None and source.expected_doc_type == target.expected_doc_type
        check_again = not same_type and ai_checks_on(db, staff.firm_id)
        detail = _finish(db, request, staff)
    if check_again:
        queue_automatic_check(staff.firm_id, upload_id)
    return detail


# --- check again ---------------------------------------------------------------------------------


def revalidate(staff: StaffContext, upload_id: UUID) -> None:
    """Queue a new AI check of a clean file of an open request (FR-AI-06). Its result replaces
    the newest one; asking twice before it arrives still gives one."""
    with tenant_session(staff.firm_id) as db:
        upload = _find(db, staff.firm_id, upload_id)
        if upload.status != "clean":
            raise UploadNotCleanError
        if load_request(db, staff.firm_id, upload.request_id).status in CLOSED_STATUSES:
            raise RequestClosedError
        firm = db.execute(select(Firm).where(Firm.id == staff.firm_id)).scalar_one()
        if not firm.ai_enabled:
            raise AiChecksOffError
        if firm.is_demo and firm.demo_ai_used >= DEMO_MAX_AI_CHECKS:
            raise DemoChecksUsedError
        newest = db.scalars(
            select(Classification.id)
            .where(Classification.firm_id == staff.firm_id, Classification.upload_id == upload_id)
            .order_by(Classification.created_at.desc(), Classification.id.desc())
            .limit(1)
        ).first()
    if not queue_recheck(staff.firm_id, upload_id, newest):
        raise UpstreamUnavailableError


# --- delete -------------------------------------------------------------------------------------


@invalidates_summary
def delete(staff: StaffContext, upload_id: UUID, request_meta: RequestMeta) -> None:
    """Any live upload of an open request, unless its item is accepted."""
    with tenant_session(staff.firm_id) as db:
        found = _find(db, staff.firm_id, upload_id)  # unlocked: ids for the lock order
        # Kept apart: `_locked_upload` refreshes this same identity-mapped object.
        request_id, item_id = found.request_id, found.item_id
        lock_firm(db, staff.firm_id)
        request = _open_request(db, staff, request_id)
        items = _lock_items(db, request, {item_id} - {None})
        upload = _locked_upload(db, staff.firm_id, upload_id, request_id)
        if upload.item_id != item_id:
            raise UploadMovedError
        item = items.get(upload.item_id) if upload.item_id is not None else None
        if item is not None and item.status == "accepted":
            raise ItemClosedError
        if upload.status == "pending_upload" and upload.completed_at is not None:
            raise UploadCompletingError  # `/complete` is copying it: its copy must not outlive it
        release_storage(db, upload)
        upload.status = "deleted"
        upload.deleted_at = datetime.now(UTC)
        key = upload.object_key
        db.flush()
        if item is not None:
            reopen_if_unanswered(db, item)
        _audit(db, staff, AuditAction.UPLOAD_DELETED, upload, request_meta)
        _recompute(db, request, staff)
    # After commit, so no row ever points at nothing; `uploads.expire_pending` retries a
    # failed delete. A scan still running finds the row no longer `scanning`. A
    # `pending_upload`'s presigned PUT stays valid until it expires: a late PUT lands a staging
    # object the hourly sweep removes.
    delete_quietly(key)
    delete_quietly(staging_key(key))


# --- helpers ------------------------------------------------------------------------------------


def _find(db: Session, firm_id: UUID, upload_id: UUID) -> Upload:
    """A live upload of the firm; deleted and abandoned ones are `404`."""
    upload = db.execute(
        select(Upload).where(
            Upload.firm_id == firm_id,
            Upload.id == upload_id,
            Upload.status.not_in(("deleted", "abandoned")),
        )
    ).scalar_one_or_none()
    if upload is None:
        raise NotFoundError
    return upload


def _open_request(db: Session, staff: StaffContext, request_id: UUID) -> DocumentRequest:
    if not lock_member(db, staff.firm_id, staff.user_id):
        raise ForbiddenError  # removed since the session was checked
    request = load_request(db, staff.firm_id, request_id, lock=True)
    if request.status in CLOSED_STATUSES:
        raise RequestClosedError
    return request


def _lock_items(
    db: Session, request: DocumentRequest, item_ids: set[UUID | None]
) -> dict[UUID, RequestItem]:
    """FOR NO KEY UPDATE (`key_share=True` renders that, not FOR KEY SHARE), in id order (two
    moves between the same items cannot deadlock)."""
    if not item_ids:
        return {}
    rows = db.scalars(
        select(RequestItem)
        .where(
            RequestItem.firm_id == request.firm_id,
            RequestItem.request_id == request.id,
            RequestItem.id.in_(item_ids),
        )
        .order_by(RequestItem.id)
        .with_for_update(key_share=True)
    ).all()
    return {item.id: item for item in rows}


def _locked_upload(db: Session, firm_id: UUID, upload_id: UUID, request_id: UUID) -> Upload:
    upload = db.execute(
        select(Upload)
        .where(
            Upload.firm_id == firm_id,
            Upload.request_id == request_id,
            Upload.id == upload_id,
            Upload.status.not_in(("deleted", "abandoned")),
        )
        .with_for_update()
        .execution_options(populate_existing=True)  # `_find` loaded it unlocked
    ).scalar_one_or_none()
    if upload is None:
        raise NotFoundError
    return upload


def _recompute(db: Session, request: DocumentRequest, staff: StaffContext) -> None:
    db.flush()
    previous = request.status
    recompute_status(db, request)
    notify_if_completed(db, request, previous, staff.user_id)
    request.updated_at = func.now()
    db.flush()


def _finish(db: Session, request: DocumentRequest, staff: StaffContext) -> RequestDetail:
    _recompute(db, request, staff)
    db.refresh(request)
    return to_detail(db, request)


def _audit(  # noqa: PLR0913 - audit.record needs all of these
    db: Session,
    staff: StaffContext,
    action: AuditAction,
    upload: Upload,
    request_meta: RequestMeta,
    *,
    moved: dict[str, str | None] | None = None,
) -> None:
    """Ids only: never the filename, key or URL."""
    record(
        db,
        staff.firm_id,
        Actor.user(staff.user_id),
        action,
        Entity("upload", upload.id),
        metadata={"request_id": str(upload.request_id), **(moved or {})},
        request_meta=request_meta,
    )
