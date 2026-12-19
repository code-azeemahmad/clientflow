"""Sending reminders: the scan's due requests, one at a time, and the manual nudge (D-44).
Never imports FastAPI.

The schedule lives in `document_requests.next_reminder_at` (D-09). The scan only finds ids;
`send_due` decides again under the request lock, so a repeated or late task sends nothing twice.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, time, timedelta
from typing import TYPE_CHECKING
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.core.db import system_session, tenant_session
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    RateLimitedError,
    UpstreamUnavailableError,
)
from app.core.request_context import RequestMeta
from app.modules.audit.actions import AuditAction
from app.modules.clients.errors import ClientArchivedError
from app.modules.firms.models import Membership
from app.modules.outbox import review
from app.modules.outbox import service as outbox
from app.modules.outbox.models import OutboxMessage
from app.modules.reminders import schedule
from app.modules.requests.models import DocumentRequest
from app.modules.requests.schemas import ReminderResult
from app.modules.requests.sending import (
    RequestNotSentError,
    audit_request,
    email_status,
    lock_with_client,
)
from app.modules.requests.service import CHASING_STATUSES, firm_timezone, lock_member
from app.modules.requests.status import RequestClosedError

if TYPE_CHECKING:  # sessions -> firms.service -> ...: a runtime import would be circular
    from app.modules.auth.sessions import StaffContext

log = structlog.get_logger()

BATCH = 500
NUDGE_EVERY = timedelta(hours=1)


class NothingToRemindError(ConflictError):
    code = "nothing_to_remind"
    default_detail = "The client has nothing left to send: the rest is waiting for your review."


def due_requests(now: datetime) -> Sequence[tuple[UUID, UUID]]:
    """(firm, request) of reminders that are due, longest waiting first, across firms."""
    with system_session() as db:
        rows = db.execute(
            text("SELECT firm_id, request_id FROM due_reminder_requests(:now, :limit)"),
            {"now": now, "limit": BATCH},
        ).all()
    return [(row.firm_id, row.request_id) for row in rows]


def send_due(firm_id: UUID, request_id: UUID) -> None:
    """Queue one request's automatic reminder if it is still due, and plan the next."""
    with tenant_session(firm_id) as db:
        try:
            request = lock_with_client(db, firm_id, request_id)
        except NotFoundError, ClientArchivedError:
            return
        queued = _remind_if_due(db, request, datetime.now(UTC))
    outbox.dispatch(firm_id, queued)


def _remind_if_due(
    db: Session, request: DocumentRequest, now: datetime
) -> outbox.QueuedEmail | None:
    due_at = request.next_reminder_at
    if (
        request.status not in CHASING_STATUSES
        or not request.reminders_enabled
        or request.reminder_count >= request.max_reminders
        or due_at is None
        or due_at > now
    ):
        return None
    timezone = firm_timezone(db, request.firm_id)
    if not schedule.is_working_time(now, timezone):  # the scan ran late
        request.next_reminder_at = schedule.next_opening(now, timezone)
        return None
    # All waiting for staff, or the last reminder was held up: look again an interval later.
    if not review.outstanding_items(db, request) or _one_is_enough(db, request, now, timezone):
        request.next_reminder_at = schedule.next_reminder_at(request, timezone, now, since=now)
        return None
    try:
        queued = outbox.queue_reminder(
            db, request, signer(db, request), now, number=request.reminder_count + 1
        )
    except (RateLimitedError, UpstreamUnavailableError) as exc:
        wait = exc.retry_after_seconds if isinstance(exc, RateLimitedError) else 0
        request.next_reminder_at = schedule.next_try(now, timedelta(seconds=wait), timezone)
        log.warning("reminder_postponed", request_id=str(request.id), reason=type(exc).__name__)
        return None
    request.reminder_count += 1
    request.last_reminder_at = now
    request.next_reminder_at = schedule.next_reminder_at(request, timezone, now)
    return queued


def _one_is_enough(db: Session, request: DocumentRequest, now: datetime, timezone: str) -> bool:
    """A reminder is still waiting to go out, or went out today: one delayed past closing time
    is sent the next working morning, when the following one may be due too."""
    today = datetime.combine(now.astimezone(ZoneInfo(timezone)), time.min, ZoneInfo(timezone))
    found = db.execute(
        select(OutboxMessage.id)
        .where(
            OutboxMessage.firm_id == request.firm_id,
            OutboxMessage.request_id == request.id,
            OutboxMessage.kind == "reminder",
            or_(OutboxMessage.status == "queued", OutboxMessage.sent_at >= today),
        )
        .limit(1)
    ).first()
    return found is not None


def nudge(staff: StaffContext, request_id: UUID, request_meta: RequestMeta) -> ReminderResult:
    """Remind the client now, whatever the hour. Not counted towards the maximum; the next
    automatic reminder is a full interval away. `429` within an hour of the last nudge, or past
    the daily email caps; `409 request_not_sent`, `request_closed`, `nothing_to_remind`."""
    firm_id = staff.firm_id
    with tenant_session(firm_id) as db:
        if not lock_member(db, firm_id, staff.user_id):
            raise ForbiddenError  # removed since the session was checked
        request = lock_with_client(db, firm_id, request_id)
        if request.status == "draft":
            raise RequestNotSentError
        if request.status not in CHASING_STATUSES:
            raise RequestClosedError
        now = datetime.now(UTC)
        last = request.last_manual_nudge_at
        if last is not None and now - last < NUDGE_EVERY:
            wait = NUDGE_EVERY - (now - last)
            raise RateLimitedError(
                int(wait.total_seconds()) + 1, "You can send one reminder an hour by hand."
            )
        if not review.outstanding_items(db, request):
            raise NothingToRemindError
        queued = outbox.queue_reminder(db, request, staff.user_id, now)
        request.last_manual_nudge_at = now
        request.next_reminder_at = schedule.next_reminder_at(
            request, firm_timezone(db, firm_id), now
        )
        audit_request(db, staff, request, AuditAction.REMINDER_REQUESTED, request_meta)
        result = ReminderResult(
            email_status=email_status(queued), next_reminder_at=request.next_reminder_at
        )
    outbox.dispatch(firm_id, queued)
    return result


def signer(db: Session, request: DocumentRequest) -> UUID:
    """Who an automatic email is from: whoever last emailed the link, else the assignee, else the
    longest-standing owner (a firm always has one)."""
    members: dict[UUID, str] = {
        row.user_id: row.role
        for row in db.execute(
            select(Membership.user_id, Membership.role)
            .where(Membership.firm_id == request.firm_id)
            .order_by(Membership.created_at, Membership.user_id)
        )
    }
    last_sender = db.scalars(
        select(OutboxMessage.template_context["staff_id"].astext)
        .where(
            OutboxMessage.firm_id == request.firm_id,
            OutboxMessage.request_id == request.id,
            OutboxMessage.kind == "request_initial",
        )
        .order_by(OutboxMessage.created_at.desc())
        .limit(1)
    ).one_or_none()
    for user_id in (UUID(last_sender) if last_sender else None, request.assigned_user_id):
        if user_id is not None and user_id in members:
            return user_id
    owner: UUID = next(user_id for user_id, role in members.items() if role == "owner")
    return owner
