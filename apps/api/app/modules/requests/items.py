"""Checklist items of a request: add, review, reorder, remove (FR-REQ-03/05/06). Never imports
FastAPI.

Every change runs with the request row locked (FOR NO KEY UPDATE), re-derives the request's
status (`status.recompute_status`) and refuses a closed request (`409 request_closed`).
Lock order: the caller's membership -> the client -> the request -> its items (as member
removal: memberships -> document_requests; as archiving: client -> requests). A member removed
meanwhile gets `403` on every item write.
Audited (owner 2026-12-15): accept, reject, not applicable, a changed note and removal: each
can close a request or change what the client is told. Deleting returns no body: refetch.
A rejection and a completed request email the client (D-43); the emails are enqueued after the
commit.
"""

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import and_, func, insert, or_, select, update
from sqlalchemy.orm import Session

from app.core.db import tenant_session
from app.core.errors import (
    ConflictError,
    FieldError,
    ForbiddenError,
    NotFoundError,
    ValidationFailedError,
)
from app.core.request_context import RequestMeta
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.clients.models import Client
from app.modules.dashboard.cache import invalidates_summary
from app.modules.notifications.service import notify_if_completed
from app.modules.outbox import service as outbox
from app.modules.outbox.service import QueuedEmail
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.requests.schemas import ItemUpdate, RequestDetail
from app.modules.requests.service import load_request, lock_member, to_detail
from app.modules.requests.status import (
    CLOSED_STATUSES,
    DONE_ITEM_STATUSES,
    RequestClosedError,
    can_review,
    recompute_status,
)
from app.modules.templates import service as templates_service
from app.modules.templates.schemas import TemplateItemIn
from app.modules.uploads.models import Upload
from app.seed.catalog import MAX_ITEMS_PER_TEMPLATE

if TYPE_CHECKING:  # sessions -> firms.service -> ...: a runtime import would be circular
    from app.modules.auth.sessions import StaffContext

_AUDITED = {
    "accepted": AuditAction.ITEM_ACCEPTED,
    "rejected": AuditAction.ITEM_REJECTED,
    "not_applicable": AuditAction.ITEM_NOT_APPLICABLE,
}


class ItemLimitError(ConflictError):
    code = "item_limit_reached"
    default_detail = f"A request can have at most {MAX_ITEMS_PER_TEMPLATE} items."


class InvalidReviewError(ConflictError):
    code = "invalid_item_transition"
    default_detail = "The item cannot move to that status from its current one."


class UploadCheckingError(ConflictError):
    code = "upload_checking"
    default_detail = "A file for this item is still being checked. Look at it first, then decide."


class ItemHasAcceptedUploadsError(ConflictError):
    code = "item_has_accepted_uploads"
    default_detail = "An item with accepted documents cannot be removed."


class LastItemError(ConflictError):
    code = "last_item"
    default_detail = "A request needs at least one item."


@invalidates_summary
def add_item(staff: StaffContext, request_id: UUID, data: TemplateItemIn) -> RequestDetail:
    """Append an item (`missing`) to an open request."""
    templates_service.check_doc_type(data.expected_doc_type, "expected_doc_type")
    with tenant_session(staff.firm_id) as db:
        request = _open_request(db, staff, request_id)
        count = _item_count(db, request)
        if count >= MAX_ITEMS_PER_TEMPLATE:
            raise ItemLimitError
        db.execute(
            insert(RequestItem).values(
                firm_id=request.firm_id, request_id=request.id, position=count, **data.model_dump()
            )
        )
        detail, completion = _finish(db, request, staff)
    outbox.dispatch(staff.firm_id, completion)
    return detail


@invalidates_summary
def update_item(
    staff: StaffContext,
    request_id: UUID,
    item_id: UUID,
    changes: ItemUpdate,
    request_meta: RequestMeta,
) -> RequestDetail:
    """Review (`status`, `status_note`) and/or move (`position`) one item."""
    with tenant_session(staff.firm_id) as db:
        request = _open_request(db, staff, request_id)
        item = _locked_item(db, request, item_id)
        rejection = None
        if changes.position is not None:
            _move(db, request, item, changes.position)
        if changes.status is not None and changes.status != item.status:
            _review(db, staff, item, changes, request_meta)
            if item.status == "rejected":
                rejection = outbox.queue_rejection(db, request, item, staff.user_id)
        elif changes.status is not None and changes.status_note not in (None, item.status_note):
            item.status_note = changes.status_note  # same status: only the note changes
            db.flush()
            _audit(db, staff, AuditAction.ITEM_NOTE_CHANGED, item, request_meta)
        detail, completion = _finish(db, request, staff)
    outbox.dispatch(staff.firm_id, rejection)
    outbox.dispatch(staff.firm_id, completion)
    return detail


@invalidates_summary
def delete_item(
    staff: StaffContext, request_id: UUID, item_id: UUID, request_meta: RequestMeta
) -> None:
    """Remove an item; `409` for an item with accepted uploads, or the request's last item."""
    with tenant_session(staff.firm_id) as db:
        request = _open_request(db, staff, request_id)
        item = _locked_item(db, request, item_id, deleting=True)
        if has_accepted_uploads(db, item):
            raise ItemHasAcceptedUploadsError
        if _item_count(db, request) == 1:
            raise LastItemError
        position = item.position
        _audit(db, staff, AuditAction.ITEM_REMOVED, item, request_meta)
        db.delete(item)
        db.flush()
        _shift(db, request, start=position + 1, end=None, by=-1)
        _, completion = _finish(db, request, staff)
    outbox.dispatch(staff.firm_id, completion)


def _has_unchecked_uploads(db: Session, item: RequestItem) -> bool:
    """A file still being scanned, or copied by `/complete`, would turn `clean` under the
    finished item (accepted or not needed) without anyone having seen it. The caller holds the
    item FOR NO KEY UPDATE, which `/complete` waits for (FOR SHARE) before it claims a file."""
    found = db.execute(
        select(Upload.id)
        .where(
            Upload.firm_id == item.firm_id,
            Upload.item_id == item.id,
            or_(
                Upload.status == "scanning",
                and_(Upload.status == "pending_upload", Upload.completed_at.is_not(None)),
            ),
        )
        .limit(1)
    ).first()
    return found is not None


def has_accepted_uploads(db: Session, item: RequestItem) -> bool:
    """FR-REQ-05: an accepted item with a clean file (uploads have no review status of their
    own; owner 2026-12-17). The caller holds the item FOR UPDATE, so no file moves in."""
    if item.status != "accepted":
        return False
    found = db.execute(
        select(Upload.id)
        .where(Upload.firm_id == item.firm_id, Upload.item_id == item.id, Upload.status == "clean")
        .limit(1)
    ).first()
    return found is not None


def _open_request(db: Session, staff: StaffContext, request_id: UUID) -> DocumentRequest:
    if not lock_member(db, staff.firm_id, staff.user_id):
        raise ForbiddenError  # removed since the session was checked (reviewed_by must be a member)
    # A queued email references the client, and that lock must come before the request's: an
    # archive holds the client while it waits for the request.
    db.execute(
        select(Client.id)
        .join(
            DocumentRequest,
            and_(DocumentRequest.firm_id == Client.firm_id, DocumentRequest.client_id == Client.id),
        )
        .where(Client.firm_id == staff.firm_id, DocumentRequest.id == request_id)
        .with_for_update(read=True, key_share=True, of=Client)
    )
    request = load_request(db, staff.firm_id, request_id, lock=True)
    if request.status in CLOSED_STATUSES:
        raise RequestClosedError
    return request


def _locked_item(
    db: Session, request: DocumentRequest, item_id: UUID, *, deleting: bool = False
) -> RequestItem:
    """FOR NO KEY UPDATE to change an item (upload FK inserts in P4 are not blocked); FOR
    UPDATE to delete it."""
    item = db.execute(
        select(RequestItem)
        .where(
            RequestItem.firm_id == request.firm_id,
            RequestItem.request_id == request.id,
            RequestItem.id == item_id,
        )
        .with_for_update(key_share=not deleting)
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError
    return item


def _item_count(db: Session, request: DocumentRequest) -> int:
    return db.execute(
        select(func.count()).where(
            RequestItem.firm_id == request.firm_id, RequestItem.request_id == request.id
        )
    ).scalar_one()


def _review(
    db: Session,
    staff: StaffContext,
    item: RequestItem,
    changes: ItemUpdate,
    request_meta: RequestMeta,
) -> None:
    target = changes.status
    if target is None or not can_review(item.status, target):
        raise InvalidReviewError(f"An item that is {item.status} cannot become {target}.")
    if target in DONE_ITEM_STATUSES and _has_unchecked_uploads(db, item):
        raise UploadCheckingError
    previous = item.status
    item.status = target
    item.status_note = changes.status_note  # cleared unless rejected / not applicable
    item.reviewed_by = staff.user_id
    item.reviewed_at = datetime.now(UTC)
    db.flush()
    action = _AUDITED.get(target)
    if action is not None:
        _audit(db, staff, action, item, request_meta, previous=previous)


def _move(db: Session, request: DocumentRequest, item: RequestItem, target: int) -> None:
    count = _item_count(db, request)
    if target >= count:
        raise ValidationFailedError(
            [
                FieldError(
                    field="position",
                    code="position_out_of_range",
                    message=f"Position must be below {count}.",
                )
            ]
        )
    current = item.position
    if target < current:
        _shift(db, request, start=target, end=current, by=1)
    elif target > current:
        _shift(db, request, start=current + 1, end=target + 1, by=-1)
    else:
        return
    db.execute(
        update(RequestItem)
        .where(
            RequestItem.firm_id == request.firm_id,
            RequestItem.request_id == request.id,
            RequestItem.id == item.id,
        )
        .values(position=target)
    )
    db.refresh(item)


def _shift(db: Session, request: DocumentRequest, *, start: int, end: int | None, by: int) -> None:
    """Move every item with `start <= position < end` by `by` (the unique key is deferred)."""
    conditions = [
        RequestItem.firm_id == request.firm_id,
        RequestItem.request_id == request.id,
        RequestItem.position >= start,
    ]
    if end is not None:
        conditions.append(RequestItem.position < end)
    db.execute(update(RequestItem).where(*conditions).values(position=RequestItem.position + by))


def _finish(
    db: Session, request: DocumentRequest, staff: StaffContext
) -> tuple[RequestDetail, QueuedEmail | None]:
    """The request after the change, and the "all done" email if that completed it."""
    db.flush()
    previous = request.status
    recompute_status(db, request)
    notify_if_completed(db, request, previous, staff.user_id)
    completion = None
    if request.status == "complete" and previous != "complete":
        completion = outbox.queue_completion(db, request, staff.user_id)
    request.updated_at = func.now()
    db.flush()
    db.refresh(request)
    return to_detail(db, request), completion


def _audit(  # noqa: PLR0913 - audit.record needs all of these
    db: Session,
    staff: StaffContext,
    action: AuditAction,
    item: RequestItem,
    request_meta: RequestMeta,
    *,
    previous: str | None = None,
) -> None:
    """Ids and statuses only: the note and titles stay out of the audit log."""
    # `from` for a status change; `status` when the status stays (note change, removal).
    state = {"from": previous} if previous is not None else {"status": item.status}
    metadata = {"request_id": str(item.request_id), **state}
    record(
        db,
        staff.firm_id,
        Actor.user(staff.user_id),
        action,
        Entity("request_item", item.id),
        metadata=metadata,
        request_meta=request_meta,
    )
