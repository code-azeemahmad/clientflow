"""Document requests (FR-REQ-01/02/08). Never imports FastAPI.

Every query runs in `tenant_session(staff.firm_id)` and also filters by `firm_id`; another
firm's request (or client, template, member) is `404`/`422`, the same as a missing one.
Sending is in `sending.py`, later periods of a recurring request in `modules/recurrence`; the
status machine is in `status.py`.

Rules (owner 2026-12-15):
- open: `draft`, `sent` or `in_progress`;
- progress: items `accepted` or `not_applicable` out of every item;
- overdue: past `due_date` in the firm's time zone while `sent` or `in_progress`.
"""

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, NoReturn, cast
from uuid import UUID

from sqlalchemy import ColumnElement, Select, func, insert, select, tuple_, update
from sqlalchemy.orm import Session

from app.core.db import tenant_session
from app.core.errors import (
    ConflictError,
    FieldError,
    ForbiddenError,
    NotFoundError,
    PlanLimitExceededError,
    RateLimitedError,
    ValidationFailedError,
)
from app.core.pagination import decode_cursor, encode_cursor
from app.core.plans import (
    ACTIVE_CLIENT_LIMITS,
    ACTIVE_SERIES_LIMITS,
    DAILY_REQUEST_LIMIT,
    DEMO_DAILY_REQUEST_LIMIT,
    MAX_SERIES_PER_CLIENT,
)
from app.core.request_context import RequestMeta
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.classification.results import current_results, to_out
from app.modules.clients.errors import ClientArchivedError
from app.modules.clients.models import Client
from app.modules.dashboard.cache import invalidates_summary
from app.modules.firms.models import Firm, Membership
from app.modules.firms.service import firm_today, get_firm
from app.modules.outbox.listing import request_emails
from app.modules.portal import links
from app.modules.recurrence.periods import MAX_TITLE, first_period, next_boundary, titled
from app.modules.reminders.schedule import next_reminder_at
from app.modules.reminders.schemas import Reminders
from app.modules.requests.models import (
    DocumentRequest,
    Recurrence,
    RequestItem,
    RequestSeries,
    RequestStatus,
)
from app.modules.requests.schemas import (
    ClientRef,
    Progress,
    RecurrenceIn,
    RecurrenceOut,
    RequestCreate,
    RequestDetail,
    RequestItemOut,
    RequestListItem,
    RequestListQuery,
    RequestOut,
    RequestPage,
    RequestSummary,
    RequestUpdate,
    UploadOut,
)
from app.modules.requests.status import CLOSED_STATUSES, DONE_ITEM_STATUSES, RequestClosedError
from app.modules.templates import service as templates_service
from app.modules.templates.schemas import TemplateItemIn
from app.modules.uploads.models import Upload, shown_status

if TYPE_CHECKING:  # sessions -> firms.service -> ...: a runtime import would be circular
    from app.modules.auth.sessions import StaffContext

OPEN_STATUSES = ("draft", "sent", "in_progress")
CHASING_STATUSES = ("sent", "in_progress")  # visible to the client, reminders running


class RecurrenceLimitError(ConflictError):
    code = "recurrence_limit_reached"
    default_detail = "This practice or client has reached its limit of recurring requests."


def is_overdue(status: str, due_date: date, today: date) -> bool:
    return status in CHASING_STATUSES and due_date < today


def open_request_count(firm_id: UUID, client_id: object) -> Select[int]:
    """Correlated count of a client's open requests (`client_id` may be a column)."""
    return (
        select(func.count())
        .select_from(DocumentRequest)
        .where(
            DocumentRequest.firm_id == firm_id,
            DocumentRequest.client_id == client_id,
            DocumentRequest.status.in_(OPEN_STATUSES),
        )
    )


def summaries_for_client(
    db: Session, firm_id: UUID, client_id: UUID, today: date
) -> list[RequestSummary]:
    """Every request of one client, newest first, with progress and overdue."""
    done = func.count(RequestItem.id).filter(RequestItem.status.in_(DONE_ITEM_STATUSES))
    rows = db.execute(
        select(
            DocumentRequest.id,
            DocumentRequest.title,
            DocumentRequest.due_date,
            DocumentRequest.status,
            func.count(RequestItem.id).label("total"),
            done.label("done"),
        )
        .outerjoin(
            RequestItem,
            (RequestItem.firm_id == DocumentRequest.firm_id)
            & (RequestItem.request_id == DocumentRequest.id),
        )
        .where(DocumentRequest.firm_id == firm_id, DocumentRequest.client_id == client_id)
        .group_by(DocumentRequest.id)
        .order_by(DocumentRequest.created_at.desc(), DocumentRequest.id)
    ).all()
    return [
        RequestSummary(
            id=row.id,
            title=row.title,
            due_date=row.due_date,
            status=row.status,
            progress=Progress(done=row.done, total=row.total),
            overdue=is_overdue(row.status, row.due_date, today),
        )
        for row in rows
    ]


def lock_open_requests(db: Session, firm_id: UUID, client_id: UUID) -> Sequence[UUID]:
    """Ids of a client's open requests, locked until the transaction ends."""
    return (
        db.execute(
            select(DocumentRequest.id)
            .where(
                DocumentRequest.firm_id == firm_id,
                DocumentRequest.client_id == client_id,
                DocumentRequest.status.in_(OPEN_STATUSES),
            )
            .order_by(DocumentRequest.id)
            .with_for_update()
        )
        .scalars()
        .all()
    )


def cancel_requests(db: Session, firm_id: UUID, request_ids: Sequence[UUID]) -> None:
    """Cancel open requests: reminders stop (no `next_reminder_at`).

    The single cancel path: every caller (client archive, `POST /requests/{id}/cancel`) uses
    it, so duties added later reach all of them: revoke portal links and sessions (FR-REQ-08,
    T4.3) and set `purge_after` (T7.4). Call with the requests locked.
    """
    if not request_ids:
        return
    now = datetime.now(UTC)
    cancelled = (
        db.execute(
            update(DocumentRequest)
            .where(
                DocumentRequest.firm_id == firm_id,
                DocumentRequest.id.in_(request_ids),
                DocumentRequest.status.in_(OPEN_STATUSES),
            )
            .values(status="cancelled", cancelled_at=now, next_reminder_at=None, updated_at=now)
            .returning(DocumentRequest.id)
        )
        .scalars()
        .all()
    )
    # Ends the client's access at once: their sessions need a live link (FR-REQ-08).
    links.revoke_links(db, firm_id, cancelled, now)


def stop_series(db: Session, firm_id: UUID, client_id: UUID) -> Sequence[UUID]:
    """Deactivate a client's recurring series so no new periods are created for them; returns
    the ids of those that were running."""
    return db.scalars(
        update(RequestSeries)
        .where(
            RequestSeries.firm_id == firm_id,
            RequestSeries.client_id == client_id,
            RequestSeries.active.is_(True),
        )
        .values(active=False)
        .returning(RequestSeries.id)
    ).all()


# --- the requests API (T3.5) ------------------------------------------------------------------

MAX_DUE_YEARS = 2  # portal links live until the due date + 14 days (security.md §3)

# `Reminders` field -> `document_requests` column.
_REMINDER_COLUMNS = {
    "enabled": "reminders_enabled",
    "interval_days": "reminder_interval_days",
    "overdue_interval_days": "overdue_interval_days",
    "send_on_due_date": "send_on_due_date",
    "max_reminders": "max_reminders",
}


def active_client_count(db: Session, firm_id: UUID) -> int:
    """Clients with a request `sent` or `in_progress` (docs/api.md §6; as of now until P7)."""
    return db.execute(
        select(func.count(func.distinct(DocumentRequest.client_id))).where(
            DocumentRequest.firm_id == firm_id, DocumentRequest.status.in_(CHASING_STATUSES)
        )
    ).scalar_one()


def check_active_client_limit(db: Session, firm_id: UUID, client_id: UUID) -> None:
    """`402 plan_limit_exceeded` when the client is not active yet and the plan is full."""
    plan = db.execute(select(Firm.plan_code).where(Firm.id == firm_id)).scalar_one()
    limit = ACTIVE_CLIENT_LIMITS[plan]  # a plan without an entry fails loudly
    if limit is None:
        return
    already_active = db.execute(
        select(DocumentRequest.id)
        .where(
            DocumentRequest.firm_id == firm_id,
            DocumentRequest.client_id == client_id,
            DocumentRequest.status.in_(CHASING_STATUSES),
        )
        .limit(1)
    ).first()
    if already_active is None and active_client_count(db, firm_id) >= limit:
        raise PlanLimitExceededError(
            limit, "Your plan's active clients are all in use. Upgrade to chase more clients."
        )


@invalidates_summary
def create_request(
    staff: StaffContext,
    data: RequestCreate,
    send: Callable[[Session, DocumentRequest], Callable[[], None]] | None = None,
    request_meta: RequestMeta | None = None,
) -> RequestDetail:
    """A draft request with its items (copied from the template, or as given). With `send`
    (`send_now`), it is sent in the same transaction; what `send` returns runs after it."""
    if data.items is not None:
        templates_service.check_doc_types(data.items)
    firm_id = staff.firm_id
    with tenant_session(firm_id) as db:
        # Lock order: firm -> memberships -> client -> request (member removal takes
        # memberships -> document_requests, archive client -> document_requests).
        check_daily_limit(db, firm_id)
        if not lock_member(db, firm_id, staff.user_id):
            raise ForbiddenError  # removed since the session was checked
        if data.assigned_user_id is not None:
            _check_member(db, firm_id, data.assigned_user_id)
        lock_live_client(db, firm_id, data.client_id)
        # The schema allows exactly one of the two.
        items = (
            templates_service.items_for_request(db, firm_id, data.template_id)
            if data.template_id is not None
            else data.items or []
        )
        check_due_date(db, firm_id, data.due_date)
        check_active_client_limit(db, firm_id, data.client_id)
        defaults = Reminders.model_validate(get_firm(db, firm_id).reminder_defaults)
        request = DocumentRequest(
            firm_id=firm_id,
            client_id=data.client_id,
            title=data.title,
            period_start=data.period_start,
            period_end=data.period_end,
            due_date=data.due_date,
            assigned_user_id=data.assigned_user_id,
            created_by=staff.user_id,
            **_reminder_columns(data.reminders.over(defaults).model_dump()),
        )
        if data.recurrence is not None:
            _start_series(db, request, data.recurrence, data.template_id)
        add_request(db, request, items)
        if data.recurrence is not None:  # it will email the client unattended
            record(
                db,
                firm_id,
                Actor.user(staff.user_id),
                AuditAction.RECURRENCE_STARTED,
                Entity("request", request.id),
                metadata={"series_id": str(request.series_id), "every": data.recurrence.every},
                request_meta=request_meta,
            )
        after_commit = send(db, request) if send is not None else None
        detail = to_detail(db, request)
    if after_commit is not None:
        after_commit()
    return detail


def add_request(db: Session, request: DocumentRequest, items: Sequence[TemplateItemIn]) -> None:
    db.add(request)
    db.flush()
    db.execute(
        insert(RequestItem),
        [
            {
                "firm_id": request.firm_id,
                "request_id": request.id,
                "position": position,
                **item.model_dump(),
            }
            for position, item in enumerate(items)
        ],
    )


MAX_DUE_OFFSET_DAYS = 90  # ck_request_series_due_offset_days_range


def _start_series(
    db: Session, request: DocumentRequest, recurrence: RecurrenceIn, template_id: UUID | None
) -> None:
    """Make a new request the first of a series: its period, title and due date set the
    pattern (D-45). Call with the firm locked (`check_daily_limit`)."""
    start = request.period_start
    if start is None:  # the schema requires it
        raise ValueError("a recurring request needs a period_start")
    period = first_period(start, recurrence.every)
    title = titled(request.title, period)
    offset = (request.due_date - period.end).days
    if request.period_end not in (None, period.end):
        _refuse("period_end", "period_mismatch", f"This period ends on {period.end}.")
    if not 1 <= offset <= MAX_DUE_OFFSET_DAYS:
        message = f"Choose a due date 1 to {MAX_DUE_OFFSET_DAYS} days after {period.end}."
        _refuse("due_date", "due_date_outside_period", message)
    if len(title) > MAX_TITLE:
        _refuse("title", "title_too_long", "Too long with the period added.")
    # The second period's request goes out as that period ends.
    second_ends = next_boundary(start, recurrence.every, period.end + timedelta(days=1))
    if second_ends <= firm_today(db, request.firm_id):  # it would all be sent at once
        _refuse("period_start", "period_too_old", "A later period has already ended: start there.")
    _check_series_limits(db, request.firm_id, request.client_id)
    series = RequestSeries(
        firm_id=request.firm_id,
        client_id=request.client_id,
        template_id=template_id,
        recurrence=recurrence.every,
        anchor_date=start,
        due_offset_days=offset,
        lead_days=recurrence.lead_days,
        next_period_start=second_ends,
    )
    db.add(series)
    db.flush()
    request.series_id, request.title, request.period_end = series.id, title, period.end


def _check_series_limits(db: Session, firm_id: UUID, client_id: UUID) -> None:
    plan = db.execute(select(Firm.plan_code).where(Firm.id == firm_id)).scalar_one()
    running = db.execute(
        select(
            func.count().label("firm"),
            func.count().filter(RequestSeries.client_id == client_id).label("client"),
        ).where(RequestSeries.firm_id == firm_id, RequestSeries.active.is_(True))
    ).one()
    if running.firm >= ACTIVE_SERIES_LIMITS[plan] or running.client >= MAX_SERIES_PER_CLIENT:
        raise RecurrenceLimitError


def _refuse(field: str, code: str, message: str) -> NoReturn:
    raise ValidationFailedError([FieldError(field=field, code=code, message=message)])


def get_request(staff: StaffContext, request_id: UUID) -> RequestDetail:
    with tenant_session(staff.firm_id) as db:
        return to_detail(db, load_request(db, staff.firm_id, request_id))


@invalidates_summary
def update_request(staff: StaffContext, request_id: UUID, changes: RequestUpdate) -> RequestDetail:
    """Edit an open request; `409 request_closed` once it is complete or cancelled."""
    firm_id = staff.firm_id
    with tenant_session(firm_id) as db:
        # Memberships before the request: the order member removal uses (no deadlock).
        if changes.assigned_user_id is not None:
            _check_member(db, firm_id, changes.assigned_user_id)
        request = load_request(db, firm_id, request_id, lock=True)
        if request.status in CLOSED_STATUSES:
            raise RequestClosedError
        if not changes.model_fields_set:
            return to_detail(db, request)
        # The schema refuses `null` for everything but the assignee: None means "not sent".
        if changes.title is not None:
            request.title = changes.title
        if changes.due_date is not None and changes.due_date != request.due_date:
            check_due_date(db, firm_id, changes.due_date)
            request.due_date = changes.due_date
            links.move_link_expiry(db, request)  # the link lives until the due date + 14 days
        if "assigned_user_id" in changes.model_fields_set:
            request.assigned_user_id = changes.assigned_user_id
        if changes.reminders is not None:
            for name, value in _reminder_columns(
                changes.reminders.model_dump(exclude_unset=True)
            ).items():
                setattr(request, name, value)
        if request.status in CHASING_STATUSES and (
            changes.due_date is not None or changes.reminders is not None
        ):
            request.next_reminder_at = next_reminder_at(
                request, firm_timezone(db, firm_id), datetime.now(UTC)
            )
        request.updated_at = func.now()
        db.flush()
        db.refresh(request)
        return to_detail(db, request)


@invalidates_summary
def cancel_request(
    staff: StaffContext, request_id: UUID, request_meta: RequestMeta
) -> RequestDetail:
    """Cancel an open request (reminders stop); `409 request_closed` when complete.
    Cancelling a cancelled request changes nothing."""
    firm_id = staff.firm_id
    with tenant_session(firm_id) as db:
        request = load_request(db, firm_id, request_id, lock=True)
        if request.status == "complete":
            raise RequestClosedError
        if request.status != "cancelled":
            previous = request.status
            cancel_requests(db, firm_id, [request.id])
            record(
                db,
                firm_id,
                Actor.user(staff.user_id),
                AuditAction.REQUEST_CANCELLED,
                Entity("request", request.id),
                metadata={"from": previous},
                request_meta=request_meta,
            )
            db.refresh(request)
        return to_detail(db, request)


def list_requests(staff: StaffContext, query: RequestListQuery) -> RequestPage:
    """Requests by due date (soonest first), then id; filters combine with AND."""
    firm_id = staff.firm_id
    total = func.count(RequestItem.id)
    done = func.count(RequestItem.id).filter(RequestItem.status.in_(DONE_ITEM_STATUSES))
    stmt = (
        select(DocumentRequest, Client.display_name, total.label("total"), done.label("done"))
        .join(
            Client,
            (Client.firm_id == DocumentRequest.firm_id) & (Client.id == DocumentRequest.client_id),
        )
        .outerjoin(
            RequestItem,
            (RequestItem.firm_id == DocumentRequest.firm_id)
            & (RequestItem.request_id == DocumentRequest.id),
        )
        .where(DocumentRequest.firm_id == firm_id, *_filters(query))
        .group_by(DocumentRequest.id, Client.display_name)
        .order_by(DocumentRequest.due_date, DocumentRequest.id)
        .limit(query.limit + 1)
    )
    with tenant_session(firm_id) as db:
        today = firm_today(db, firm_id)
        rows = db.execute(stmt).all()
    page, more = rows[: query.limit], len(rows) > query.limit
    last = page[-1][0] if page else None
    return RequestPage(
        items=[
            RequestListItem(
                id=request.id,
                client=ClientRef(id=request.client_id, display_name=name),
                title=request.title,
                due_date=request.due_date,
                status=cast("RequestStatus", request.status),  # limited by a CHECK
                progress=Progress(done=done_count, total=total_count),
                overdue=is_overdue(request.status, request.due_date, today),
                assigned_user_id=request.assigned_user_id,
            )
            for request, name, total_count, done_count in page
        ],
        next_cursor=encode_cursor([last.due_date.isoformat(), str(last.id)])
        if more and last
        else None,
    )


def _filters(query: RequestListQuery) -> list[Any]:
    conditions: list[Any] = []
    if query.status is not None:
        conditions.append(DocumentRequest.status == query.status)
    if query.client_id is not None:
        conditions.append(DocumentRequest.client_id == query.client_id)
    if query.due_before is not None:
        conditions.append(DocumentRequest.due_date <= query.due_before)
    if query.assigned_to is not None:
        conditions.append(DocumentRequest.assigned_user_id == query.assigned_to)
    if query.cursor:
        conditions.append(
            tuple_(DocumentRequest.due_date, DocumentRequest.id) > _cursor_key(query.cursor)
        )
    return conditions


def _cursor_key(cursor: str) -> tuple[date, UUID]:
    raw_date, raw_id = decode_cursor(cursor, 2)
    try:
        return date.fromisoformat(raw_date), UUID(raw_id)
    except ValueError:
        raise ValidationFailedError(
            [FieldError(field="cursor", code="invalid_cursor", message="Invalid cursor.")]
        ) from None


def firm_timezone(db: Session, firm_id: UUID) -> str:
    return db.execute(select(Firm.timezone).where(Firm.id == firm_id)).scalar_one()


def lock_live_client(db: Session, firm_id: UUID, client_id: UUID) -> None:
    """FOR NO KEY UPDATE on the client: waits for an archive in progress (which locks FOR
    UPDATE), so a request is never added to a client being archived."""
    archived_at = db.execute(
        select(Client.archived_at)
        .where(Client.firm_id == firm_id, Client.id == client_id)
        .with_for_update(key_share=True)
    ).first()
    if archived_at is None:
        raise NotFoundError("No such client.")
    if archived_at[0] is not None:
        raise ClientArchivedError("Archived clients cannot get new requests.")


def check_due_date(db: Session, firm_id: UUID, due_date: date) -> None:
    """Today or later in the firm's time zone, and at most `MAX_DUE_YEARS` ahead."""
    today = firm_today(db, firm_id)
    if due_date < today:
        code, message = "due_date_in_past", "Due date is in the past."
    elif due_date > today.replace(year=today.year + MAX_DUE_YEARS, day=min(today.day, 28)):
        code, message = "due_date_too_far", f"Due date is more than {MAX_DUE_YEARS} years away."
    else:
        return
    raise ValidationFailedError([FieldError(field="due_date", code=code, message=message)])


def lock_member(db: Session, firm_id: UUID, user_id: UUID) -> bool:
    """FOR KEY SHARE on a membership: a removal waits until this transaction ends, so the
    check holds when the row is written (and a removal in progress is waited for)."""
    found = db.execute(
        select(Membership.user_id)
        .where(Membership.firm_id == firm_id, Membership.user_id == user_id)
        .with_for_update(read=True, key_share=True)
    ).first()
    return found is not None


def check_daily_limit(db: Session, firm_id: UUID) -> None:
    """`429` once the firm created its daily share of requests (counted under the firm lock)."""
    is_demo = db.execute(
        select(Firm.is_demo).where(Firm.id == firm_id).with_for_update(key_share=True)
    ).scalar_one()
    limit = DEMO_DAILY_REQUEST_LIMIT if is_demo else DAILY_REQUEST_LIMIT
    since = datetime.now(UTC) - timedelta(days=1)
    created = db.execute(
        select(func.count()).where(
            DocumentRequest.firm_id == firm_id, DocumentRequest.created_at > since
        )
    ).scalar_one()
    if created >= limit:
        raise RateLimitedError(3600, f"A practice can create {limit} requests a day.")


def _check_member(db: Session, firm_id: UUID, user_id: UUID) -> None:
    if not lock_member(db, firm_id, user_id):
        raise ValidationFailedError(
            [
                FieldError(
                    field="assigned_user_id",
                    code="not_a_member",
                    message="Not a member of this practice.",
                )
            ]
        )


def _reminder_columns(values: dict[str, Any]) -> dict[str, Any]:
    return {_REMINDER_COLUMNS[name]: value for name, value in values.items()}


def load_request(
    db: Session, firm_id: UUID, request_id: UUID, *, lock: bool = False
) -> DocumentRequest:
    """A request of the firm (`404` otherwise); `lock` takes it FOR NO KEY UPDATE."""
    query = select(DocumentRequest).where(
        DocumentRequest.firm_id == firm_id, DocumentRequest.id == request_id
    )
    # FOR NO KEY UPDATE: item and upload inserts that reference the request are not blocked.
    request = db.execute(
        query.with_for_update(key_share=True) if lock else query
    ).scalar_one_or_none()
    if request is None:
        raise NotFoundError
    return request


def to_detail(db: Session, request: DocumentRequest) -> RequestDetail:
    items = db.scalars(
        select(RequestItem)
        .where(RequestItem.firm_id == request.firm_id, RequestItem.request_id == request.id)
        .order_by(RequestItem.position)
        .execution_options(populate_existing=True)  # positions may have moved in bulk
    ).all()
    name = db.execute(
        select(Client.display_name).where(
            Client.firm_id == request.firm_id, Client.id == request.client_id
        )
    ).scalar_one()
    today = firm_today(db, request.firm_id)
    done = sum(1 for item in items if item.status in DONE_ITEM_STATUSES)
    out = RequestOut.model_validate(
        {
            "id": request.id,
            "client": ClientRef(id=request.client_id, display_name=name),
            "title": request.title,
            "period_start": request.period_start,
            "period_end": request.period_end,
            "due_date": request.due_date,
            "status": request.status,
            "overdue": is_overdue(request.status, request.due_date, today),
            "progress": Progress(done=done, total=len(items)),
            "assigned_user_id": request.assigned_user_id,
            "created_by": request.created_by,
            "reminders": Reminders(
                enabled=request.reminders_enabled,
                interval_days=request.reminder_interval_days,
                overdue_interval_days=request.overdue_interval_days,
                send_on_due_date=request.send_on_due_date,
                max_reminders=request.max_reminders,
            ),
            "reminder_count": request.reminder_count,
            "next_reminder_at": request.next_reminder_at,
            "recurrence": _recurrence(db, request),
            "sent_at": request.sent_at,
            "completed_at": request.completed_at,
            "cancelled_at": request.cancelled_at,
            "created_at": request.created_at,
            "updated_at": request.updated_at,
        }
    )
    return RequestDetail(
        request=out,
        items=[RequestItemOut.model_validate(item) for item in items],
        uploads=_uploads(db, request),
        emails=request_emails(db, request.firm_id, request.id),
    )


def _recurrence(db: Session, request: DocumentRequest) -> RecurrenceOut | None:
    if request.series_id is None:
        return None
    series = db.scalars(
        select(RequestSeries).where(
            RequestSeries.firm_id == request.firm_id, RequestSeries.id == request.series_id
        )
    ).one()
    return RecurrenceOut(
        every=cast("Recurrence", series.recurrence),  # limited by a CHECK
        lead_days=series.lead_days,
        active=series.active,
        next_send_on=series.next_send_on if series.active else None,
    )


def _uploads(db: Session, request: DocumentRequest) -> list[UploadOut]:
    return uploads_out(db, request.firm_id, Upload.request_id == request.id)


def uploads_out(db: Session, firm_id: UUID, condition: ColumnElement[bool]) -> list[UploadOut]:
    """The firm's uploads that match, as staff see them, with their AI results; oldest first."""
    rows = db.scalars(
        select(Upload)
        .where(
            Upload.firm_id == firm_id,
            condition,
            Upload.status.not_in(("deleted", "abandoned")),
        )
        .order_by(Upload.created_at, Upload.id)
        .execution_options(populate_existing=True)  # a move or delete may have just changed it
    ).all()
    results = current_results(db, firm_id, [upload.id for upload in rows])
    return [
        UploadOut.model_validate(  # validated: the columns are plain text in the model
            {
                "id": upload.id,
                "item_id": upload.item_id,
                "filename": upload.original_filename,
                "status": shown_status(upload.status, upload.completed_at),
                "content_type": upload.detected_content_type or upload.declared_content_type,
                "size_bytes": upload.size_bytes,
                "page_count": upload.page_count,
                "uploaded_by_kind": upload.uploaded_by_kind,
                "created_at": upload.created_at,
                "scanned_at": upload.scanned_at,
                "ai_check": to_out(results.get(upload.id)),
            }
        )
        for upload in rows
    ]
