"""Creating and sending the next request of a recurring series, and stopping a series
(FR-REQ-07, D-45). Never imports FastAPI.

`request_series.next_period_start` is the day after the period the next request asks for: the
request goes out `lead_days` before it, as that period ends. Request and series change in one
transaction under the series lock, and `(series_id, period_start)` is unique, so a repeated
task creates nothing twice. A request that cannot be sent is not created; the next scan tries
again.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

import structlog
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.db import system_session, tenant_session
from app.core.errors import (
    ConflictError,
    PlanLimitExceededError,
    RateLimitedError,
    UpstreamUnavailableError,
)
from app.core.request_context import RequestMeta
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.clients.errors import ClientArchivedError
from app.modules.dashboard.cache import invalidate_summary
from app.modules.firms.service import firm_today
from app.modules.notifications.service import notify_recurrence_blocked
from app.modules.outbox import service as outbox
from app.modules.recurrence.periods import Period, next_boundary, period_ending_before, retitled
from app.modules.reminders.schedule import is_working_time
from app.modules.reminders.service import signer
from app.modules.requests import service as requests_service
from app.modules.requests.models import DocumentRequest, RequestItem, RequestSeries
from app.modules.requests.schemas import RequestDetail
from app.modules.requests.sending import audit_request, mark_sent
from app.modules.templates import service as templates_service
from app.modules.templates.schemas import TemplateItemIn

if TYPE_CHECKING:  # sessions -> firms.service -> ...: a runtime import would be circular
    from app.modules.auth.sessions import StaffContext

log = structlog.get_logger()

# Series a full plan blocks stay due and come first (oldest period), so this is well above
# what one firm may have (`plans.MAX_ACTIVE_SERIES`).
BATCH = 5_000
# A request created after its due date (a long outage, or a plan that stayed full) still
# gives the client this long.
LATE_REQUEST_DUE_IN = timedelta(days=7)


class NotRecurringError(ConflictError):
    code = "request_not_recurring"
    default_detail = "This request does not repeat."


def due_series(now: datetime) -> Sequence[tuple[UUID, UUID]]:
    """(firm, series) whose next request is due, oldest period first, across firms."""
    with system_session() as db:
        rows = db.execute(
            text("SELECT firm_id, series_id FROM due_recurrences(:today, :limit)"),
            {"today": now.date(), "limit": BATCH},
        ).all()
    return [(row.firm_id, row.series_id) for row in rows]


def generate_next(firm_id: UUID, series_id: UUID) -> None:
    """Create and send a series' next request if it is due and can be sent now."""
    try:
        with tenant_session(firm_id) as db:
            queued = _create_and_send(db, firm_id, series_id, datetime.now(UTC))
    except (RateLimitedError, UpstreamUnavailableError) as exc:
        log.info("recurrence_postponed", series_id=str(series_id), reason=type(exc).__name__)
        return
    except PlanLimitExceededError:
        log.info("recurrence_postponed", series_id=str(series_id), reason="plan_limit")
        with tenant_session(firm_id) as db:
            _tell_staff(db, firm_id, series_id)
        return
    if queued is not None:
        invalidate_summary(firm_id)
        outbox.dispatch(firm_id, queued)


def _create_and_send(
    db: Session, firm_id: UUID, series_id: UUID, now: datetime
) -> outbox.QueuedEmail | None:
    if not is_working_time(now, requests_service.firm_timezone(db, firm_id)):
        return None
    # Lock order: firm -> memberships -> client -> series. The firm lock also keeps two runs
    # of one firm apart.
    requests_service.check_daily_limit(db, firm_id)
    previous = _latest_request(db, firm_id, series_id)
    if previous is None:
        return None
    sender_id = signer(db, previous)
    if not requests_service.lock_member(db, firm_id, sender_id):
        return None  # being removed right now: the next scan finds someone else
    assignee = previous.assigned_user_id
    if assignee is not None and not requests_service.lock_member(db, firm_id, assignee):
        assignee = None
    try:
        requests_service.lock_live_client(db, firm_id, previous.client_id)
    except ClientArchivedError:
        return None
    series = _lock_series(db, firm_id, series_id)
    today = firm_today(db, firm_id)
    if not series.active or series.next_period_start - timedelta(days=series.lead_days) > today:
        return None
    requests_service.check_active_client_limit(db, firm_id, series.client_id)

    request = _next_request(series, previous, today)
    request.assigned_user_id = assignee
    request.created_by = sender_id
    requests_service.add_request(db, request, _items(db, series, previous))
    series.next_period_start = next_boundary(
        series.anchor_date, series.recurrence, series.next_period_start
    )
    queued, _ = mark_sent(db, request, sender_id, now)
    record(db, firm_id, Actor.SYSTEM, AuditAction.REQUEST_SENT, Entity("request", request.id))
    return queued


def _next_request(series: RequestSeries, previous: DocumentRequest, today: date) -> DocumentRequest:
    """The next period's request, set up like the previous one."""
    period = period_ending_before(series.anchor_date, series.recurrence, series.next_period_start)
    due = period.end + timedelta(days=series.due_offset_days)
    before = (
        Period(previous.period_start, previous.period_end)
        if previous.period_start is not None and previous.period_end is not None
        else None
    )
    return DocumentRequest(
        firm_id=series.firm_id,
        client_id=series.client_id,
        series_id=series.id,
        title=retitled(previous.title, before, period),
        period_start=period.start,
        period_end=period.end,
        due_date=due if due >= today else today + LATE_REQUEST_DUE_IN,
        reminders_enabled=previous.reminders_enabled,
        reminder_interval_days=previous.reminder_interval_days,
        overdue_interval_days=previous.overdue_interval_days,
        send_on_due_date=previous.send_on_due_date,
        max_reminders=previous.max_reminders,
    )


def _items(
    db: Session, series: RequestSeries, previous: DocumentRequest
) -> Sequence[TemplateItemIn]:
    """The template's items as they are now; the previous request's when the series has no
    template, or it was archived."""
    if series.template_id is not None:
        try:
            return templates_service.items_for_request(db, series.firm_id, series.template_id)
        except templates_service.TemplateArchivedError:
            pass  # archiving a template is about new requests, not this client's routine
    rows = db.scalars(
        select(RequestItem)
        .where(RequestItem.firm_id == series.firm_id, RequestItem.request_id == previous.id)
        .order_by(RequestItem.position)
    ).all()
    return [
        TemplateItemIn.model_construct(
            title=row.title,
            help_text=row.help_text,
            expected_doc_type=row.expected_doc_type,
            required=row.required,
            allow_multiple=row.allow_multiple,
        )
        for row in rows
    ]


def _latest_request(db: Session, firm_id: UUID, series_id: UUID) -> DocumentRequest | None:
    return db.scalars(
        select(DocumentRequest)
        .where(DocumentRequest.firm_id == firm_id, DocumentRequest.series_id == series_id)
        .order_by(DocumentRequest.period_start.desc())
        .limit(1)
    ).one_or_none()


def _lock_series(db: Session, firm_id: UUID, series_id: UUID) -> RequestSeries:
    return db.execute(
        select(RequestSeries)
        .where(RequestSeries.firm_id == firm_id, RequestSeries.id == series_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).scalar_one()


def _tell_staff(db: Session, firm_id: UUID, series_id: UUID) -> None:
    """Once per period: the scan finds the series again every hour."""
    series = _lock_series(db, firm_id, series_id)
    previous = _latest_request(db, firm_id, series_id)
    if previous is not None and series.active:
        notify_recurrence_blocked(db, previous, series.next_period_start)


def stop(staff: StaffContext, request_id: UUID, request_meta: RequestMeta) -> RequestDetail:
    """Create no more requests in this request's series; the request itself is untouched.
    `409 request_not_recurring` for a one-off request. Stopping again changes nothing."""
    firm_id = staff.firm_id
    with tenant_session(firm_id) as db:
        request = requests_service.load_request(db, firm_id, request_id)
        if request.series_id is None:
            raise NotRecurringError
        series = _lock_series(db, firm_id, request.series_id)
        if series.active:
            series.active = False
            audit_request(db, staff, request, AuditAction.RECURRENCE_STOPPED, request_meta)
            db.flush()
        return requests_service.to_detail(db, request)
