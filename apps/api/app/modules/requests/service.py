"""Document requests. Never imports FastAPI.

T3.3 holds the rules other modules need now (open requests, progress, overdue, cancelling a
client's open requests); creating, sending and the status machine arrive in T3.5.

Rules (owner 2026-12-15):
- open: `draft`, `sent` or `in_progress`;
- progress: items `accepted` or `not_applicable` out of every item;
- overdue: past `due_date` in the firm's time zone while `sent` or `in_progress`.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import Select, func, select, update
from sqlalchemy.orm import Session

from app.modules.requests.models import DocumentRequest, RequestItem, RequestSeries
from app.modules.requests.schemas import Progress, RequestSummary

OPEN_STATUSES = ("draft", "sent", "in_progress")
CHASING_STATUSES = ("sent", "in_progress")  # visible to the client, reminders running
DONE_ITEM_STATUSES = ("accepted", "not_applicable")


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
    T4.x) and set `purge_after` (T7.4).
    """
    if not request_ids:
        return
    now = datetime.now(UTC)
    db.execute(
        update(DocumentRequest)
        .where(
            DocumentRequest.firm_id == firm_id,
            DocumentRequest.id.in_(request_ids),
            DocumentRequest.status.in_(OPEN_STATUSES),
        )
        .values(status="cancelled", cancelled_at=now, next_reminder_at=None, updated_at=now)
    )


def stop_series(db: Session, firm_id: UUID, client_id: UUID) -> None:
    """Deactivate a client's recurring series so no new periods are created for them."""
    db.execute(
        update(RequestSeries)
        .where(
            RequestSeries.firm_id == firm_id,
            RequestSeries.client_id == client_id,
            RequestSeries.active.is_(True),
        )
        .values(active=False)
    )
