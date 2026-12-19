"""Sending a request, rotating its portal link and staff previews (docs/api.md). Never imports
FastAPI.

`send` and `rotate` issue a link and queue the email that carries it, in one transaction; the
link is never returned to staff. The email task is enqueued after the commit.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import tenant_session
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.core.request_context import RequestMeta
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.dashboard.cache import invalidates_summary
from app.modules.firms.models import Firm
from app.modules.outbox import service as outbox
from app.modules.outbox.service import QueuedEmail
from app.modules.portal import links
from app.modules.requests.models import DocumentRequest
from app.modules.requests.schemas import LinkEmailOut, SendResult
from app.modules.requests.service import (
    CHASING_STATUSES,
    check_active_client_limit,
    check_due_date,
    load_request,
    lock_live_client,
    lock_member,
)
from app.modules.requests.status import CLOSED_STATUSES, RequestClosedError, apply_status

if TYPE_CHECKING:
    from app.modules.auth.sessions import StaffContext

# A client can open the portal of these: a complete request still shows what was sent.
LINKABLE_STATUSES = (*CHASING_STATUSES, "complete")


class RequestAlreadySentError(ConflictError):
    code = "request_already_sent"
    default_detail = "This request has already been sent."


class RequestNotSentError(ConflictError):
    code = "request_not_sent"
    default_detail = "Send this request before creating a portal link."


@invalidates_summary
def send_request(staff: StaffContext, request_id: UUID, request_meta: RequestMeta) -> SendResult:
    """Draft -> sent, with a new portal link. `409 request_already_sent` / `request_closed`;
    `402` when the client is not active yet and the plan's active clients are used."""
    firm_id = staff.firm_id
    with tenant_session(firm_id) as db:
        # Lock order: firm -> memberships -> client -> request -> links. The firm row lock
        # serialises sends, so two of them cannot both take the last active-client slot.
        db.execute(select(Firm.id).where(Firm.id == firm_id).with_for_update(key_share=True))
        if not lock_member(db, firm_id, staff.user_id):
            raise ForbiddenError  # removed since the session was checked
        request = _lock_with_client(db, firm_id, request_id)
        if request.status in CLOSED_STATUSES:
            raise RequestClosedError
        if request.status != "draft":
            raise RequestAlreadySentError
        check_due_date(db, firm_id, request.due_date)  # a draft may have sat past its due date
        check_active_client_limit(db, firm_id, request.client_id)
        now = datetime.now(UTC)
        queued, expires_at = mark_sent(db, staff, request, now, request_meta)
    dispatch(firm_id, queued)
    return SendResult(sent_at=now, email_status=_email_status(queued), expires_at=expires_at)


def mark_sent(
    db: Session,
    staff: StaffContext,
    request: DocumentRequest,
    now: datetime,
    request_meta: RequestMeta,
) -> tuple[QueuedEmail, datetime]:
    """A checked, locked draft becomes `sent`, with its link and email. Returns the email (to
    `dispatch` after the commit) and the link's expiry."""
    apply_status(request, "sent", now)
    request.updated_at = now
    # TODO(T5.3): set `next_reminder_at` (the reminder engine owns that calculation).
    queued, expires_at = outbox.queue_link_email(db, request, staff.user_id, now, first=True)
    _audit(db, staff, request, AuditAction.REQUEST_SENT, request_meta)
    return queued, expires_at


def send_on_create(
    staff: StaffContext, request_meta: RequestMeta
) -> Callable[[Session, DocumentRequest], Callable[[], None]]:
    """`send_now`, for `create_request`: it holds the locks and checked the due date and the
    client limit."""

    def send(db: Session, request: DocumentRequest) -> Callable[[], None]:
        queued, _ = mark_sent(db, staff, request, datetime.now(UTC), request_meta)
        return partial(dispatch, staff.firm_id, queued)

    return send


def dispatch(firm_id: UUID, queued: QueuedEmail) -> None:
    """After the commit. Demo emails are stored only; a broker outage is logged, and the
    stale sweep sends the row later."""
    if queued.suppressed:
        return
    # Imported here: the API imports task modules only to enqueue (no broker at import).
    from app.workers.tasks.emails import enqueue_email  # noqa: PLC0415

    enqueue_email(firm_id, queued.message_id)


def _email_status(queued: QueuedEmail) -> Literal["queued", "suppressed"]:
    return "suppressed" if queued.suppressed else "queued"


def rotate_link(staff: StaffContext, request_id: UUID, request_meta: RequestMeta) -> LinkEmailOut:
    """Email a new link for a sent request; the old one and its sessions stop working.
    `409 request_not_sent` for a draft, `request_closed` once cancelled."""
    firm_id = staff.firm_id
    with tenant_session(firm_id) as db:
        if not lock_member(db, firm_id, staff.user_id):
            raise ForbiddenError
        request = _lock_with_client(db, firm_id, request_id)
        if request.status == "draft":
            raise RequestNotSentError
        if request.status not in LINKABLE_STATUSES:
            raise RequestClosedError
        queued, expires_at = outbox.queue_link_email(
            db, request, staff.user_id, datetime.now(UTC), first=False
        )
        _audit(db, staff, request, AuditAction.PORTAL_LINK_ROTATED, request_meta)
    dispatch(firm_id, queued)
    return LinkEmailOut(email_status=_email_status(queued), expires_at=expires_at)


def open_preview(staff: StaffContext, request_id: UUID, request_meta: RequestMeta) -> str:
    """A read-only portal session for the staff member ("Open as client"), drafts included;
    returns the raw token for the cookie. `409 request_closed` once cancelled."""
    firm_id = staff.firm_id
    with tenant_session(firm_id) as db:
        # FOR KEY SHARE on the membership: a removal (which deletes previews) waits for us.
        if not lock_member(db, firm_id, staff.user_id):
            raise ForbiddenError
        # An archived client's portal is closed (complete requests stay complete on archive).
        request = _lock_with_client(db, firm_id, request_id)
        if request.status == "cancelled":
            raise RequestClosedError
        token = links.start_preview(db, request, staff.user_id, request_meta)
        _audit(db, staff, request, AuditAction.PORTAL_PREVIEW_OPENED, request_meta)
        return token


def _lock_with_client(db: Session, firm_id: UUID, request_id: UUID) -> DocumentRequest:
    """The request, locked after its client: the client lock waits for an archive or an
    email change in progress (both revoke links), so a link is never issued behind them.
    `409 client_archived` for an archived client."""
    client_id = db.execute(
        select(DocumentRequest.client_id).where(
            DocumentRequest.firm_id == firm_id, DocumentRequest.id == request_id
        )
    ).scalar_one_or_none()
    if client_id is None:
        raise NotFoundError
    lock_live_client(db, firm_id, client_id)
    return load_request(db, firm_id, request_id, lock=True)


def _audit(
    db: Session,
    staff: StaffContext,
    request: DocumentRequest,
    action: AuditAction,
    request_meta: RequestMeta,
) -> None:
    record(
        db,
        staff.firm_id,
        Actor.user(staff.user_id),
        action,
        Entity("request", request.id),
        request_meta=request_meta,
    )
