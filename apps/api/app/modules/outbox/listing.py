"""What staff see of the outbox: the list, and an email as the client gets it but without the
portal link, which only ever goes to the client (docs/security.md §3). Never imports FastAPI."""

from datetime import datetime
from typing import TYPE_CHECKING, get_args
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session, load_only

from app.core.db import tenant_session
from app.core.errors import FieldError, NotFoundError, ValidationFailedError
from app.core.pagination import decode_cursor, encode_cursor
from app.integrations.email.render import render
from app.modules.outbox import review
from app.modules.outbox.models import NotSentReason, OutboxMessage
from app.modules.outbox.schemas import ClientEmailKind, EmailOut, OutboxPage, OutboxQuery
from app.modules.outbox.service import is_member

if TYPE_CHECKING:  # sessions -> firms.service -> ...: a runtime import would be circular
    from app.modules.auth.sessions import StaffContext

_CLIENT_KINDS = get_args(ClientEmailKind)
_REASONS = frozenset(get_args(NotSentReason))


REQUEST_EMAILS = 50
# Everything `_out` reads: `template_context` can be 64 KB a row.
_LISTED = load_only(
    OutboxMessage.request_id,
    OutboxMessage.kind,
    OutboxMessage.to_email,
    OutboxMessage.subject,
    OutboxMessage.status,
    OutboxMessage.error,
    OutboxMessage.created_at,
    OutboxMessage.sent_at,
)


def request_emails(db: Session, firm_id: UUID, request_id: UUID) -> list[EmailOut]:
    """The request's newest emails, newest first (its page's timeline)."""
    rows = db.scalars(
        select(OutboxMessage)
        .options(_LISTED)
        .where(
            OutboxMessage.firm_id == firm_id,
            OutboxMessage.request_id == request_id,
            OutboxMessage.kind.in_(_CLIENT_KINDS),
        )
        .order_by(OutboxMessage.created_at.desc(), OutboxMessage.id.desc())
        .limit(REQUEST_EMAILS)
    ).all()
    return [_out(row) for row in rows]


def list_emails(staff: StaffContext, query: OutboxQuery) -> OutboxPage:
    """The firm's emails to clients, newest first, then id."""
    statement = (
        select(OutboxMessage)
        .options(_LISTED)
        .where(OutboxMessage.firm_id == staff.firm_id, OutboxMessage.kind.in_(_CLIENT_KINDS))
    )
    if query.status is not None:
        statement = statement.where(OutboxMessage.status == query.status)
    if query.cursor is not None:
        statement = statement.where(
            tuple_(OutboxMessage.created_at, OutboxMessage.id) < tuple_(*_decode(query.cursor))
        )
    statement = statement.order_by(OutboxMessage.created_at.desc(), OutboxMessage.id.desc())
    with tenant_session(staff.firm_id) as db:
        rows = db.scalars(statement.limit(query.limit + 1)).all()
        page = rows[: query.limit]
        return OutboxPage(
            items=[_out(row) for row in page],
            next_cursor=(
                encode_cursor([page[-1].created_at.isoformat(), str(page[-1].id)])
                if len(rows) > query.limit
                else None
            ),
        )


def _out(row: OutboxMessage) -> EmailOut:
    reason = row.error if row.error is None or row.error in _REASONS else "refused"
    return EmailOut.model_validate(
        {
            "id": row.id,
            "request_id": row.request_id,
            "kind": row.kind,
            "to_email": row.to_email,
            "subject": row.subject,
            "status": row.status,
            "reason": reason,
            "created_at": row.created_at,
            "sent_at": row.sent_at,
        }
    )


def _decode(cursor: str) -> tuple[datetime, UUID]:
    created, last_id = decode_cursor(cursor, 2)
    try:
        return datetime.fromisoformat(created), UUID(last_id)
    except ValueError:
        raise ValidationFailedError(
            [FieldError(field="cursor", code="invalid_cursor", message="Invalid cursor.")]
        ) from None


def preview_html(staff: StaffContext, message_id: UUID) -> str:
    """The email's HTML, with a note where the private link would be. One that was never sent
    and lists documents shows them as they are now, if it was not yet decided what it says."""
    with tenant_session(staff.firm_id) as db:
        row = db.execute(
            select(OutboxMessage).where(
                OutboxMessage.firm_id == staff.firm_id,
                OutboxMessage.id == message_id,
                OutboxMessage.kind.in_(_CLIENT_KINDS),
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError
        context = row.template_context
        if "can_reply" not in context:  # decided when it is sent
            can_reply = is_member(db, staff.firm_id, UUID(context["staff_id"]))
            context = context | {"can_reply": can_reply}
        subject = row.subject
        if row.kind in review.LISTING_KINDS and "items" not in context:
            current = review.current_content(db, row)
            items, subject = current if current is not None else ([], subject)
            context = context | {"items": items}
        return render(row.template_name, context | {"subject": subject, "link": None}).html
