"""The review queue (FR-AI-05): every item waiting for staff, across the firm's open requests.
Never imports FastAPI.

The items are those the dashboard counts as awaiting review. Ones with a file that looks wrong or
cannot be read come first, then the ones waiting longest.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row, Select, case, func, select, true, tuple_

from app.core.db import tenant_session
from app.core.errors import FieldError, ValidationFailedError
from app.core.pagination import decode_cursor, encode_cursor
from app.modules.auth.sessions import StaffContext
from app.modules.classification.models import Classification
from app.modules.classification.results import PROBLEMS
from app.modules.classification.schemas import ReviewQueueQuery
from app.modules.clients.models import Client
from app.modules.dashboard.service import AWAITING_REVIEW_STATUSES
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.requests.schemas import (
    ClientRef,
    RequestItemOut,
    ReviewQueueItem,
    ReviewQueuePage,
    ReviewRequestRef,
    UploadOut,
)
from app.modules.requests.service import CHASING_STATUSES, uploads_out
from app.modules.uploads.models import Upload


def list_queue(staff: StaffContext, query: ReviewQueueQuery) -> ReviewQueuePage:
    """Two steps: places in the queue first, then everything about the page's items only. In one
    statement the planner may work the whole queue out again for every row."""
    waiting = _waiting(staff.firm_id).subquery()
    key = (waiting.c.rank, waiting.c.since, waiting.c.item_id)
    places = select(*key).order_by(*key).limit(query.limit + 1)
    if query.cursor is not None:
        places = places.where(tuple_(*key) > tuple_(*_decode(query.cursor)))
    with tenant_session(staff.firm_id) as db:
        found = db.execute(places).all()
        page = found[: query.limit]
        ids = [place.item_id for place in page]
        rows = {row.RequestItem.id: row for row in db.execute(_details(staff.firm_id, ids))}
        requests = {row.DocumentRequest.id for row in rows.values()}  # for the index
        of_page = Upload.request_id.in_(requests) & Upload.item_id.in_(ids)
        uploads = uploads_out(db, staff.firm_id, of_page)
        return ReviewQueuePage(
            items=[
                _out(place, rows[place.item_id], [f for f in uploads if f.item_id == place.item_id])
                for place in page
                if place.item_id in rows  # removed between the two reads
            ],
            next_cursor=_cursor(page[-1]) if len(found) > query.limit else None,
        )


def _details(firm_id: UUID, item_ids: list[UUID]) -> Select[RequestItem, DocumentRequest, str]:
    return (
        select(RequestItem, DocumentRequest, Client.display_name)
        .join(
            DocumentRequest,
            (DocumentRequest.firm_id == RequestItem.firm_id)
            & (DocumentRequest.id == RequestItem.request_id),
        )
        .join(
            Client,
            (Client.firm_id == DocumentRequest.firm_id) & (Client.id == DocumentRequest.client_id),
        )
        .where(RequestItem.firm_id == firm_id, RequestItem.id.in_(item_ids))
    )


def _waiting(firm_id: UUID) -> Select[UUID, int, datetime]:
    """Each waiting item with its place in the queue."""
    newest = (
        select(Classification.decision, Classification.expected_doc_type)
        .where(Classification.firm_id == firm_id, Classification.upload_id == Upload.id)
        .order_by(Classification.created_at.desc(), Classification.id.desc())
        .limit(1)
        .correlate(Upload)
        .lateral()
    )
    problem = func.bool_or(
        newest.c.decision.in_(PROBLEMS)
        & (newest.c.expected_doc_type == RequestItem.expected_doc_type)  # still current (D-47)
    )
    return (
        select(
            RequestItem.id.label("item_id"),
            case((problem, 0), else_=1).label("rank"),
            # Waiting since its first clean file; one the client has no document for, since then.
            func.coalesce(func.min(Upload.scanned_at), RequestItem.updated_at).label("since"),
        )
        .join(
            DocumentRequest,
            (DocumentRequest.firm_id == RequestItem.firm_id)
            & (DocumentRequest.id == RequestItem.request_id),
        )
        .outerjoin(
            Upload,
            (Upload.firm_id == RequestItem.firm_id)
            & (Upload.request_id == RequestItem.request_id)  # for the index
            & (Upload.item_id == RequestItem.id)
            & (Upload.status == "clean"),
        )
        .outerjoin(newest, true())
        .where(
            RequestItem.firm_id == firm_id,
            RequestItem.status.in_(AWAITING_REVIEW_STATUSES),
            DocumentRequest.status.in_(CHASING_STATUSES),
        )
        .group_by(RequestItem.id)
    )


def _out(
    place: Row[*tuple[Any, ...]], row: Row[*tuple[Any, ...]], uploads: list[UploadOut]
) -> ReviewQueueItem:
    request: DocumentRequest = row.DocumentRequest
    return ReviewQueueItem(
        item=RequestItemOut.model_validate(row.RequestItem),
        request=ReviewRequestRef(
            id=request.id,
            title=request.title,
            period_start=request.period_start,
            period_end=request.period_end,
            due_date=request.due_date,
        ),
        client=ClientRef(id=request.client_id, display_name=row.display_name),
        uploads=uploads,
        has_problem=place.rank == 0,
        waiting_since=place.since,
    )


def _cursor(place: Row[*tuple[Any, ...]]) -> str:
    return encode_cursor([str(place.rank), place.since.isoformat(), str(place.item_id)])


def _decode(cursor: str) -> tuple[int, datetime, UUID]:
    rank, since, item_id = decode_cursor(cursor, 3)
    try:
        if rank not in ("0", "1"):
            raise ValueError(rank)
        moment = datetime.fromisoformat(since)
        if moment.tzinfo is None:
            raise ValueError(since)
        return int(rank), moment, UUID(item_id)
    except ValueError:
        raise ValidationFailedError(
            [FieldError(field="cursor", code="invalid_cursor", message="Invalid cursor.")]
        ) from None
