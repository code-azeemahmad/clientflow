"""What an email about a review, or a reminder, says is decided when it is sent: "please
replace" collects rejections for a few minutes, and a reminder lists what is still missing, so
items, link and subject are only known then (D-43, D-44).

The first attempt fixes them in the row, under the same locks the review takes, and every retry
sends exactly that. Never imports FastAPI.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_token, portal_token
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.clients.models import Client
from app.modules.firms.models import Firm
from app.modules.outbox.models import NotSentReason, OutboxMessage
from app.modules.portal import links
from app.modules.requests.models import DocumentRequest, RequestItem

SETTLED_KINDS = ("item_rejected", "request_complete", "reminder")
LISTING_KINDS = ("item_rejected", "reminder")  # they list items, fixed when they are sent
# The context CHECK is 64 KB and the longest titles and names take 45 of them.
_NOTES_BUDGET_BYTES = 16_000


@dataclass(frozen=True)
class Dropped:
    """Do not send. `suppressed`: there is nothing left to say. `failed`: it cannot be sent."""

    status: Literal["suppressed", "failed"]
    reason: NotSentReason


_LINK_GONE = Dropped("failed", "link_no_longer_works")
_NOTHING_TO_REPLACE = Dropped("suppressed", "nothing_to_replace")
_NOTHING_TO_REMIND = Dropped("suppressed", "nothing_to_remind")
_OPEN = ("sent", "in_progress")


def settle(db: Session, row: OutboxMessage, now: datetime) -> str | Dropped | None:
    """The portal token to send with a queued review email, fixing its content the first time.

    The link is the request's live one, so earlier emails and open sessions keep working; a new
    one is issued only when none is live (or its token cannot be rebuilt). Locks client ->
    request -> email, as the writers do; None when another run finished the row meanwhile.

    Every attempt checks that something is still left to replace: an email held back for hours
    must not ask for a document that was accepted since.
    """
    request = _lock_request(db, row)
    db.refresh(row, with_for_update=True)
    if row.status != "queued":
        return None
    if request is None:
        return _LINK_GONE
    context = row.template_context
    current = _content(db, request, row)
    if isinstance(current, Dropped):
        return current
    content, subject = current

    live = links.live_link_hash(db, request, now)
    if "link_message_id" in context:  # settled by an earlier attempt
        token = portal_token(UUID(context["link_message_id"]))
        return token if live == hash_token(token) else _LINK_GONE
    source = _message_behind(db, request, live) if live is not None else None
    if source is None:
        source = row.id
        links.issue_link(db, request, portal_token(source), now)
        record(
            db,
            row.firm_id,
            Actor.SYSTEM,
            AuditAction.PORTAL_LINK_ROTATED,
            Entity("request", request.id),
        )
    row.template_context = context | content | {"link_message_id": str(source)}
    row.subject = subject
    db.flush()
    return portal_token(source)


def current_content(db: Session, row: OutboxMessage) -> tuple[list[dict[str, str]], str] | None:
    """The items and subject an email not sent yet would have now; None when it has nothing
    left to say. For showing only: no locks, and nothing is fixed."""
    request = db.scalars(
        select(DocumentRequest).where(
            DocumentRequest.firm_id == row.firm_id, DocumentRequest.id == row.request_id
        )
    ).one_or_none()
    current = _content(db, request, row) if request is not None else None
    if current is None or isinstance(current, Dropped):
        return None
    content, subject = current
    return content["items"], subject


def _content(
    db: Session, request: DocumentRequest, row: OutboxMessage
) -> tuple[dict[str, Any], str] | Dropped:
    """What the email would say now (template values, subject), or that it has nothing to say."""
    if row.kind == "item_rejected":
        rejected = _still_rejected(db, request, row.template_context["item_ids"])
        if not rejected or request.status not in _OPEN:
            return _NOTHING_TO_REPLACE
        return {"items": listed_items(rejected)}, rejected_subject(rejected, request.title)
    if row.kind == "reminder":
        outstanding = outstanding_items(db, request)
        if not outstanding or request.status not in _OPEN:
            return _NOTHING_TO_REMIND
        return {"items": listed_items(outstanding)}, reminder_subject(outstanding, request.title)
    return {}, row.subject


def outstanding_items(db: Session, request: DocumentRequest) -> list[RequestItem]:
    """What the client still has to send (FR-REM-02), in checklist order."""
    return list(
        db.scalars(
            select(RequestItem)
            .where(
                RequestItem.firm_id == request.firm_id,
                RequestItem.request_id == request.id,
                RequestItem.status.in_(("missing", "rejected")),
            )
            .order_by(RequestItem.position)
        )
    )


def reminder_subject(items: list[RequestItem], request_title: str) -> str:
    count = "1 document" if len(items) == 1 else f"{len(items)} documents"
    return f"Reminder: {count} still needed: {request_title}"


def listed_items(items: list[RequestItem]) -> list[dict[str, str]]:
    """Titles and notes for the email. Notes are cut only when together they would not fit."""
    notes = [item.status_note or "" for item in items]
    if sum(_stored_size(note) for note in notes) > _NOTES_BUDGET_BYTES:
        notes = [_cut(note, _NOTES_BUDGET_BYTES // len(notes)) for note in notes]
    return [{"title": item.title, "note": note} for item, note in zip(items, notes, strict=True)]


def _stored_size(note: str) -> int:
    """Bytes in the row's JSON text, where quotes, backslashes and line breaks take two."""
    return len(json.dumps(note, ensure_ascii=False).encode())


def _cut(note: str, limit: int) -> str:
    if _stored_size(note) <= limit:
        return note
    while _stored_size(f"{note}…") > limit:
        note = note[: len(note) * 9 // 10]
    return f"{note}…"


def rejected_subject(items: list[RequestItem], request_title: str) -> str:
    if len(items) == 1:
        return f"Please replace: {items[0].title}"
    return f"Please replace {len(items)} documents: {request_title}"


def _lock_request(db: Session, row: OutboxMessage) -> DocumentRequest | None:
    """The email's request, locked after its client; None when the client must not be written to
    any more (archived, or the address changed since) or the practice is gone."""
    client = db.execute(
        select(Client.email)
        .join(Firm, Firm.id == Client.firm_id)
        .where(
            Client.firm_id == row.firm_id,
            Client.id == row.client_id,
            Client.archived_at.is_(None),
            Firm.deleted_at.is_(None),
        )
        .with_for_update(key_share=True, of=Client)
    ).one_or_none()
    if client is None or client.email.lower() != row.to_email.lower():
        return None
    return db.execute(
        select(DocumentRequest)
        .where(DocumentRequest.firm_id == row.firm_id, DocumentRequest.id == row.request_id)
        .with_for_update(key_share=True)
    ).scalar_one_or_none()


def _still_rejected(db: Session, request: DocumentRequest, item_ids: Any) -> list[RequestItem]:
    return list(
        db.scalars(
            select(RequestItem)
            .where(
                RequestItem.firm_id == request.firm_id,
                RequestItem.request_id == request.id,
                RequestItem.id.in_([UUID(item_id) for item_id in item_ids]),
                RequestItem.status == "rejected",
            )
            .order_by(RequestItem.position)
        )
    )


def _message_behind(db: Session, request: DocumentRequest, live: bytes) -> UUID | None:
    """The email whose id the live link's token was derived from (D-42); None when there is
    none, e.g. after `SECRET_KEY` was rotated."""
    message_ids = db.scalars(
        select(OutboxMessage.id)
        .where(OutboxMessage.firm_id == request.firm_id, OutboxMessage.request_id == request.id)
        .order_by(OutboxMessage.created_at.desc())
    )
    return next((id_ for id_ in message_ids if hash_token(portal_token(id_)) == live), None)
