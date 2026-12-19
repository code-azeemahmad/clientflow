"""Client uploads through the portal (docs/architecture.md §7, D-36). Never imports FastAPI.

1. `presign`: checks, inserts a `pending_upload` row and signs a PUT to the staging key.
2. The browser PUTs the file straight to storage.
3. `complete`: claims the row (`completed_at`), checks the staged object (HEAD: size and type
   as declared), copies it to the final key pinned to the checked ETag, then marks it
   `scanning`, counts it against the firm's storage and enqueues the scan. Storage calls run
   between two short transactions so no row lock is held over the network; the claim stops a
   second `complete` from copying another version over the first.
4. `delete`: the client's own upload, while its item is not accepted.

Lock order (docs/database.md): firms -> document_requests -> portal_links ->
request_items -> uploads, the same as staff item writes and sending. Keys, URLs and filenames
are never logged.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.db import tenant_session
from app.core.errors import (
    ConflictError,
    DomainError,
    FieldError,
    NotFoundError,
    PlanLimitExceededError,
    UpstreamUnavailableError,
    ValidationFailedError,
)
from app.core.plans import (
    DEMO_MAX_UPLOAD_BYTES,
    DEMO_MAX_UPLOADS,
    MAX_UPLOADS_PER_ITEM,
    STORAGE_LIMITS,
)
from app.core.request_context import RequestMeta
from app.integrations.storage import get_storage
from app.integrations.storage.base import (
    STAGING_SUFFIX,
    ObjectChangedError,
    ObjectNotFoundError,
    StorageError,
    staging_key,
)
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Entity
from app.modules.firms.models import Firm
from app.modules.portal.sessions import (
    PortalContext,
    PortalSessionError,
    audit_client,
    lock_live_link,
    require_client,
)
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.requests.service import CHASING_STATUSES
from app.modules.requests.status import DONE_ITEM_STATUSES, RequestClosedError
from app.modules.uploads.models import Upload, object_key

log = structlog.get_logger()

PRESIGN_LIFETIME = timedelta(minutes=5)
# A presigned PUT can land a staged file until it expires, even after the row is deleted or
# rejected: presigns reserve the declared size of uncounted uploads this recent (+ margin).
RESERVATION_WINDOW = PRESIGN_LIFETIME + timedelta(minutes=10)
LIVE_UPLOADS = ("pending_upload", "scanning", "clean")  # count toward an item's uploads
# In `storage_bytes_used`: passed `/complete` and still stored. The scan (T4.6) deletes an
# infected file and must take its size off the counter when it does.
COUNTED_UPLOADS = ("scanning", "clean")


class ItemClosedError(ConflictError):
    code = "item_closed"
    default_detail = "This item is already done; nothing more is needed for it."


class ItemHasUploadError(ConflictError):
    code = "item_has_upload"
    default_detail = "This item takes one file. Remove the current one first."


class ItemUploadLimitError(ConflictError):
    code = "item_upload_limit"
    default_detail = f"An item takes at most {MAX_UPLOADS_PER_ITEM} files."


class UploadNotPendingError(ConflictError):
    code = "upload_not_pending"
    default_detail = "This upload has already been completed or has expired."


class UploadCompletingError(ConflictError):
    code = "upload_completing"
    default_detail = "This file is still being checked. Try again in a moment."


class UploadMovedError(ConflictError):
    code = "upload_moved"
    default_detail = "The file was moved meanwhile. Reload and try again."


class UploadNotReceivedError(ConflictError):
    code = "upload_not_received"
    default_detail = "The file has not arrived yet. Upload it again."


class StorageFullError(PlanLimitExceededError):
    def __init__(self, limit: int) -> None:
        super().__init__(limit, "The practice's storage is full. Ask your accountant.")


@dataclass(frozen=True)
class Presigned:
    upload_id: UUID
    url: str  # never stored or logged
    content_type: str
    expires_at: datetime


# --- presign ----------------------------------------------------------------------------------


def presign(
    portal: PortalContext, item_id: UUID, filename: str, content_type: str, size: int
) -> Presigned:
    link_id = require_client(portal)
    firm_id, request_id = portal.firm_id, portal.request_id
    upload_id = uuid4()
    with tenant_session(firm_id) as db:
        # The firm row lock makes the demo cap and the storage check exact; the item lock
        # serialises presigns of one item (single-file rule, per-item cap).
        plan, is_demo, used = lock_firm(db, firm_id)
        _check_size(size, is_demo=is_demo)
        _lock_open_request(db, portal)
        item = _lock_item(db, firm_id, request_id, item_id, share=False)
        check_item_takes_upload(db, item)
        if is_demo:
            _check_demo_uploads(db, firm_id)
        limit = STORAGE_LIMITS[plan]
        # Checked again (without the reservation) when the file is counted at `/complete`.
        if used + _reserved(db, firm_id) + size > limit:
            raise StorageFullError(limit)
        db.add(
            Upload(
                id=upload_id,
                firm_id=firm_id,
                request_id=request_id,
                item_id=item.id,
                uploaded_by_kind="client",
                link_id=link_id,
                object_key=object_key(firm_id, request_id, upload_id),
                original_filename=filename,
                declared_content_type=content_type,
                size_bytes=size,
            )
        )
        db.flush()
    url = get_storage().presign_put(  # local signing: no network call
        staging_key(object_key(firm_id, request_id, upload_id)),
        content_type,
        size,
        PRESIGN_LIFETIME,
    )
    return Presigned(upload_id, url, content_type, datetime.now(UTC) + PRESIGN_LIFETIME)


def lock_firm(db: Session, firm_id: UUID) -> tuple[str, bool, int]:
    plan, is_demo, used = db.execute(
        select(Firm.plan_code, Firm.is_demo, Firm.storage_bytes_used)
        .where(Firm.id == firm_id)
        .with_for_update(key_share=True)
    ).one()
    return plan, is_demo, used


def _reserved(db: Session, firm_id: UUID) -> int:
    """Declared bytes of recent uploads not yet counted, whose staged file may still land."""
    since = datetime.now(UTC) - RESERVATION_WINDOW
    return db.execute(
        select(func.coalesce(func.sum(Upload.size_bytes), 0)).where(
            Upload.firm_id == firm_id,
            Upload.created_at > since,
            Upload.status.not_in(COUNTED_UPLOADS),
        )
    ).scalar_one()


def _check_size(size: int, *, is_demo: bool) -> None:
    if is_demo and size > DEMO_MAX_UPLOAD_BYTES:
        raise ValidationFailedError(
            [
                FieldError(
                    field="size_bytes",
                    code="file_too_large",
                    message="Demo accounts take files up to 5 MB.",
                )
            ]
        )


def _check_demo_uploads(db: Session, firm_id: UUID) -> None:
    started = db.execute(
        select(func.count()).select_from(Upload).where(Upload.firm_id == firm_id)
    ).scalar_one()
    if started >= DEMO_MAX_UPLOADS:
        raise PlanLimitExceededError(DEMO_MAX_UPLOADS, "This demo has used all its uploads.")


def check_item_takes_upload(db: Session, item: RequestItem) -> None:
    if item.status in DONE_ITEM_STATUSES:
        raise ItemClosedError
    live = db.execute(
        select(func.count())
        .select_from(Upload)
        .where(
            Upload.firm_id == item.firm_id,
            Upload.item_id == item.id,
            Upload.status.in_(LIVE_UPLOADS),
        )
    ).scalar_one()
    # A rejected item takes a new file next to the rejected one.
    if not item.allow_multiple and live and item.status != "rejected":
        raise ItemHasUploadError
    if live >= MAX_UPLOADS_PER_ITEM:
        raise ItemUploadLimitError


def _lock_open_request(db: Session, portal: PortalContext) -> None:
    """The request, open, and the session's link, still live. FOR SHARE: waits for a cancel,
    a status change or a new link in progress."""
    status = db.execute(
        select(DocumentRequest.status)
        .where(DocumentRequest.firm_id == portal.firm_id, DocumentRequest.id == portal.request_id)
        .with_for_update(read=True)
    ).scalar_one()
    if status not in CHASING_STATUSES:
        raise RequestClosedError
    lock_live_link(db, portal)


def _lock_item(
    db: Session, firm_id: UUID, request_id: UUID, item_id: UUID | None, *, share: bool
) -> RequestItem:
    """FOR SHARE to read its state, FOR NO KEY UPDATE to change it or count its uploads."""
    query = select(RequestItem).where(
        RequestItem.firm_id == firm_id,
        RequestItem.request_id == request_id,
        RequestItem.id == item_id,
    )
    item = db.execute(
        query.with_for_update(read=True) if share else query.with_for_update(key_share=True)
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError
    return item


# --- complete ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Claimed:
    final_key: str
    item_id: UUID | None
    size: int
    content_type: str


def complete(
    portal: PortalContext, upload_id: UUID, request_meta: RequestMeta
) -> Literal["checking", "file_rejected"]:
    link_id = require_client(portal)
    firm_id = portal.firm_id
    claimed = _claim(portal, link_id, upload_id)
    try:
        accepted = _check_and_copy(firm_id, upload_id, claimed)
    except Exception:
        # Not received, storage down, or a bug: undo the claim so the client can try again.
        # Only this claim writes the final key, so a copy that may have landed can go.
        delete_quietly(claimed.final_key)
        _unclaim(firm_id, upload_id)
        raise
    if not accepted:
        return "file_rejected"
    refusal = _mark_scanning(portal, upload_id, claimed, request_meta)
    if refusal is not None:
        delete_quietly(claimed.final_key)  # the row is abandoned or gone: nothing points here
        raise refusal
    _enqueue_scan(firm_id, upload_id)
    return "checking"


def _check_and_copy(firm_id: UUID, upload_id: UUID, claimed: _Claimed) -> bool:
    """HEAD the staged file, copy it to the final key pinned to the checked ETag, delete it.
    False when it was rejected (not as declared, or changed since the HEAD)."""
    storage = get_storage()
    staged = staging_key(claimed.final_key)
    try:
        info = storage.head(staged)
    except StorageError:
        raise UpstreamUnavailableError from None
    if info is None:  # the PUT has not finished
        raise UploadNotReceivedError
    if info.size != claimed.size or info.content_type != claimed.content_type or not info.etag:
        _reject(firm_id, upload_id, claimed.final_key, reason="mismatch")
        return False
    try:
        storage.copy(staged, claimed.final_key, info.etag)
    except ObjectChangedError, ObjectNotFoundError:  # replaced or removed since the HEAD
        _reject(firm_id, upload_id, claimed.final_key, reason="changed")
        return False
    except StorageError:  # transient: the staged file is intact
        raise UpstreamUnavailableError from None
    delete_quietly(staged)
    return True


def _claim(portal: PortalContext, link_id: UUID, upload_id: UUID) -> _Claimed:
    """Mark the upload as being completed (`completed_at`), once."""
    with tenant_session(portal.firm_id) as db:
        _lock_open_request(db, portal)
        # The item before the upload (lock order, as `delete`); an item lock held keeps the
        # upload's `item_id` from changing (it is only nulled by deleting the item).
        _check_item_open(db, portal, _find_item_id(db, portal, link_id, upload_id))
        upload = _own_upload(db, portal, link_id, upload_id)
        if upload.status != "pending_upload" or upload.completed_at is not None:
            raise UploadNotPendingError
        upload.completed_at = datetime.now(UTC)
        return _Claimed(
            upload.object_key, upload.item_id, upload.size_bytes, upload.declared_content_type
        )


def _check_item_open(db: Session, portal: PortalContext, item_id: UUID | None) -> None:
    """The item still takes files: not accepted, not marked not applicable, not removed."""
    if item_id is None:
        raise ItemClosedError
    item = _lock_item(db, portal.firm_id, portal.request_id, item_id, share=True)
    if item.status in DONE_ITEM_STATUSES:
        raise ItemClosedError


def _unclaim(firm_id: UUID, upload_id: UUID) -> None:
    with tenant_session(firm_id) as db:
        db.execute(
            update(Upload)
            .where(
                Upload.firm_id == firm_id,
                Upload.id == upload_id,
                Upload.status == "pending_upload",
            )
            .values(completed_at=None)
        )


def _reject(firm_id: UUID, upload_id: UUID, final_key: str, *, reason: str) -> None:
    """Not what was declared, or changed while being checked: the row first, then both
    objects (`uploads.expire_pending` retries a failed delete)."""
    with tenant_session(firm_id) as db:
        db.execute(
            update(Upload)
            .where(
                Upload.firm_id == firm_id,
                Upload.id == upload_id,
                Upload.status == "pending_upload",
            )
            .values(status="rejected_type", scan_result=reason)
        )
    delete_quietly(staging_key(final_key))
    delete_quietly(final_key)
    log.info("upload_rejected", upload_id=str(upload_id), reason=reason)


def _mark_scanning(
    portal: PortalContext, upload_id: UUID, claimed: _Claimed, request_meta: RequestMeta
) -> DomainError | None:
    """`scanning` and counted in the firm's storage, under the firm row lock, if the request
    and item are still open, the link works and the storage limit holds; otherwise the
    upload is abandoned and the refusal returned (raising here would roll the abandon back)."""
    firm_id = portal.firm_id
    with tenant_session(firm_id) as db:
        plan, _, used = lock_firm(db, firm_id)
        refusal = _refusal(db, portal, claimed, used, STORAGE_LIMITS[plan])
        changed = db.execute(
            update(Upload)
            .where(
                Upload.firm_id == firm_id,
                Upload.id == upload_id,
                Upload.status == "pending_upload",
            )
            .values(status="abandoned" if refusal else "scanning")
            .returning(Upload.id)
        ).scalar_one_or_none()
        if changed is None:  # deleted by the client or expired by the cleanup meanwhile
            return UploadNotPendingError()
        if refusal is not None:
            return refusal
        db.execute(
            update(Firm)
            .where(Firm.id == firm_id)
            .values(storage_bytes_used=Firm.storage_bytes_used + claimed.size)
        )
        audit_client(
            db,
            portal,
            AuditAction.UPLOAD_COMPLETED,
            Entity("upload", upload_id),
            request_meta,
            metadata={"size_bytes": claimed.size},
        )
    return None


def _refusal(
    db: Session, portal: PortalContext, claimed: _Claimed, used: int, limit: int
) -> DomainError | None:
    """Why the claimed upload can no longer be counted, re-checked under the locks."""
    try:
        _lock_open_request(db, portal)
        _check_item_open(db, portal, claimed.item_id)
    except (RequestClosedError, PortalSessionError, ItemClosedError, NotFoundError) as refused:
        return refused
    if used + claimed.size > limit:
        return StorageFullError(limit)
    return None


def _enqueue_scan(firm_id: UUID, upload_id: UUID) -> None:
    # Imported here: the API imports task modules only to enqueue (no broker at import).
    from app.workers.tasks.uploads import enqueue_scan  # noqa: PLC0415

    enqueue_scan(firm_id, upload_id)


# --- delete -----------------------------------------------------------------------------------


def delete(portal: PortalContext, upload_id: UUID, request_meta: RequestMeta) -> None:
    """The client's own upload, while its item is not accepted (FR-PORT-05)."""
    link_id = require_client(portal)
    firm_id = portal.firm_id
    with tenant_session(firm_id) as db:
        # An unlocked read for the item id, so the locks below follow the lock order
        # (module docstring); `_own_upload` re-reads it.
        item_id = _find_item_id(db, portal, link_id, upload_id)
        lock_firm(db, firm_id)
        _lock_open_request(db, portal)
        item = (
            _lock_item(db, firm_id, portal.request_id, item_id, share=False)
            if item_id is not None
            else None
        )
        if item is not None and item.status == "accepted":
            raise ItemClosedError
        upload = _own_upload(db, portal, link_id, upload_id)
        if upload.status == "deleted":
            raise NotFoundError
        if upload.item_id != item_id:  # staff moved it since the unlocked read: not our lock
            raise UploadMovedError
        if upload.status == "pending_upload" and upload.completed_at is not None:
            raise UploadCompletingError  # `/complete` is copying it: its copy must not outlive it
        release_storage(db, upload)
        upload.status = "deleted"
        upload.deleted_at = datetime.now(UTC)
        key = upload.object_key
        db.flush()
        if item is not None:
            reopen_if_unanswered(db, item)
        audit_client(
            db, portal, AuditAction.UPLOAD_DELETED, Entity("upload", upload_id), request_meta
        )
    # After commit, so no row ever points at nothing; `uploads.expire_pending` retries a
    # failed delete.
    delete_quietly(key)
    delete_quietly(staging_key(key))


def _find_item_id(
    db: Session, portal: PortalContext, link_id: UUID, upload_id: UUID
) -> UUID | None:
    found = db.execute(
        select(Upload.item_id).where(
            Upload.firm_id == portal.firm_id,
            Upload.request_id == portal.request_id,
            Upload.id == upload_id,
            Upload.link_id == link_id,
            Upload.status != "deleted",
        )
    ).one_or_none()
    if found is None:
        raise NotFoundError
    item_id: UUID | None = found.item_id
    return item_id


def release_storage(db: Session, upload: Upload) -> None:
    """Take a counted upload's size off the firm's storage (the firm row is locked)."""
    if upload.status in COUNTED_UPLOADS:
        db.execute(
            update(Firm)
            .where(Firm.id == upload.firm_id)
            .values(storage_bytes_used=Firm.storage_bytes_used - upload.size_bytes)
        )


def reopen_if_unanswered(db: Session, item: RequestItem) -> None:
    """After a file left a received item: `missing` again without a clean file. An item that
    was rejected still has its note (the scan keeps it): it is `rejected` again, with the
    reason, once no clean file is newer than the rejection."""
    if item.status != "received":
        return
    was_rejected = item.status_note is not None
    answers = select(Upload.id).where(
        Upload.firm_id == item.firm_id,
        Upload.item_id == item.id,
        Upload.status == "clean",
    )
    if was_rejected:
        answers = answers.where(Upload.scanned_at > item.reviewed_at)
    if db.execute(answers.limit(1)).first() is None:
        item.status = "rejected" if was_rejected else "missing"


def _own_upload(db: Session, portal: PortalContext, link_id: UUID, upload_id: UUID) -> Upload:
    """The upload, locked, if this session's link made it (D-35); `404` otherwise."""
    upload = db.execute(
        select(Upload)
        .where(
            Upload.firm_id == portal.firm_id,
            Upload.request_id == portal.request_id,
            Upload.id == upload_id,
            Upload.link_id == link_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if upload is None:
        raise NotFoundError
    return upload


def delete_quietly(key: str) -> bool:
    """Delete one object; False when storage failed (`uploads.expire_pending` retries)."""
    try:
        get_storage().delete(key)
    except StorageError as exc:
        # The key ends in the upload's id (`.incoming` for staging): log the id, never the key.
        upload_id = key.rsplit("/", 1)[-1].removesuffix(STAGING_SUFFIX)
        log.warning("upload_object_delete_failed", upload_id=upload_id, error=type(exc).__name__)
        return False
    return True
