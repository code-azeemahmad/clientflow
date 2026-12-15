"""Dashboard counts for the signed-in firm (FR-REQ-10), cached per firm for 30 seconds."""

from datetime import date, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

import structlog
from pydantic import ValidationError
from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from app.core import cache
from app.core.db import tenant_session
from app.modules.dashboard.cache import SUMMARY_KEY, SUMMARY_TTL_SECONDS, invalidate_summary
from app.modules.dashboard.schemas import DashboardSummary
from app.modules.firms.service import firm_today
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.requests.service import CHASING_STATUSES, OPEN_STATUSES
from app.modules.requests.status import DONE_ITEM_STATUSES

log = structlog.get_logger()

if TYPE_CHECKING:  # sessions -> firms.service -> ...: a runtime import would be circular
    from app.modules.auth.sessions import StaffContext

DUE_SOON_DAYS = 7
AWAITING_REVIEW_STATUSES = ("received", "na_proposed")


def get_summary(staff: StaffContext) -> DashboardSummary:
    # The firm comes from the session, never from the request: a cache hit skips RLS.
    firm_id = staff.firm_id
    cached = cache.get_or_set(
        SUMMARY_KEY,
        SUMMARY_TTL_SECONDS,
        lambda: _compute(firm_id).model_dump(mode="json"),
        firm_id=firm_id,
    )
    try:
        return DashboardSummary.model_validate(cached)
    except ValidationError:
        # An entry of another shape (written before a deploy changed the schema): the cache
        # fails open, so drop it and answer from the database.
        log.warning("dashboard_cache_entry_invalid")
        invalidate_summary(firm_id)
        return _compute(firm_id)


def _compute(firm_id: UUID) -> DashboardSummary:
    with tenant_session(firm_id) as db:
        return _summary(db, firm_id, firm_today(db, firm_id))


def _summary(db: Session, firm_id: UUID, today: date) -> DashboardSummary:
    """One statement: two single-row aggregates (requests, items) side by side."""
    chasing = DocumentRequest.status.in_(CHASING_STATUSES)
    requests = (
        select(
            func.count().label("open"),
            func.count().filter(chasing, DocumentRequest.due_date < today).label("overdue"),
            func.count()
            .filter(
                chasing,
                DocumentRequest.due_date.between(today, today + timedelta(days=DUE_SOON_DAYS)),
            )
            .label("due_7d"),
        )
        .where(DocumentRequest.firm_id == firm_id, DocumentRequest.status.in_(OPEN_STATUSES))
        .subquery()
    )
    items = (
        select(
            func.count()
            .filter(RequestItem.status.in_(AWAITING_REVIEW_STATUSES))
            .label("awaiting_review"),
            func.count().filter(RequestItem.status.in_(DONE_ITEM_STATUSES)).label("done"),
            func.count().label("total"),
        )
        .join(
            DocumentRequest,
            (DocumentRequest.firm_id == RequestItem.firm_id)
            & (DocumentRequest.id == RequestItem.request_id),
        )
        .where(RequestItem.firm_id == firm_id, chasing)
        .subquery()
    )
    # Both sides are exactly one row: `ON true` pairs them (a deliberate cross join).
    row = db.execute(select(requests, items).select_from(requests.join(items, true()))).one()
    return DashboardSummary(
        open=row.open,
        overdue=row.overdue,
        due_7d=row.due_7d,
        awaiting_review=row.awaiting_review,
        completion_pct=row.done * 100 // row.total if row.total else None,
    )
