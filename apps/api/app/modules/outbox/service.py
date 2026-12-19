"""The email outbox: write the row with the change it announces, send it from a task
(docs/security.md §3, decision D-42). Never imports FastAPI.

A portal link email stores no token. `queue_link_email` issues the link for
`portal_token(message.id)`, and `deliver` derives the same token again, so every retry sends an
identical message and the raw token is never at rest.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.core.db import system_session, tenant_session
from app.core.plans import (
    LINK_EMAIL_PER_ADDRESS_RATE,
    LINK_EMAIL_PER_FIRM_RATE,
    LINK_EMAIL_TOTAL_RATE,
)
from app.core.ratelimit import enforce, identity, parse_rate
from app.core.request_context import strip_control_characters
from app.core.security import hash_token, portal_token
from app.integrations.email import from_address, get_email_sender
from app.integrations.email.base import (
    EmailMessage,
    EmailRejectedError,
    EmailSender,
    format_sender,
)
from app.integrations.email.render import render
from app.modules.auth.models import User
from app.modules.clients.models import Client
from app.modules.firms.models import Firm
from app.modules.outbox.models import OutboxMessage
from app.modules.portal import links
from app.modules.portal.models import PortalLink
from app.modules.requests.models import DocumentRequest, RequestItem

log = structlog.get_logger()

# A queued row this old has lost its task (the retries take about five minutes).
STALE_AFTER = timedelta(minutes=15)
# Past this it is not worth sending, and Resend has forgotten the idempotency key.
GIVE_UP_AFTER = timedelta(hours=24)
BATCH = 200

_ADDRESS_RATE = parse_rate(LINK_EMAIL_PER_ADDRESS_RATE)
_FIRM_RATE = parse_rate(LINK_EMAIL_PER_FIRM_RATE)
_TOTAL_RATE = parse_rate(LINK_EMAIL_TOTAL_RATE)


@dataclass(frozen=True)
class QueuedEmail:
    message_id: UUID
    suppressed: bool  # demo firms: stored, never sent


def queue_link_email(
    db: Session,
    request: DocumentRequest,
    sender_user_id: UUID,
    now: datetime,
    *,
    first: bool,
) -> tuple[QueuedEmail, datetime]:
    """Issue the request's new portal link and store the email carrying it. Call with the
    client and request rows locked; after the commit, enqueue `emails.send` unless suppressed.
    Raises `RateLimitError` past the daily caps (demo firms send nothing and are exempt)."""
    firm_id = request.firm_id
    firm = db.execute(
        select(Firm.name, Firm.is_demo, Firm.timezone).where(Firm.id == firm_id)
    ).one()
    client = db.execute(
        select(Client.display_name, Client.email).where(
            Client.firm_id == firm_id, Client.id == request.client_id
        )
    ).one()
    staff = db.execute(select(User.full_name, User.email).where(User.id == sender_user_id)).one()
    if not firm.is_demo:
        _enforce_email_caps(firm_id, client.email)

    message_id = uuid4()
    expires_at = links.issue_link(db, request, portal_token(message_id), now)
    titles = db.scalars(
        select(RequestItem.title)
        .where(RequestItem.firm_id == firm_id, RequestItem.request_id == request.id)
        .order_by(RequestItem.position)
    ).all()
    due = _day(request.due_date)
    # The link expires at midnight starting the next day, so name the last day it works.
    last_day = (expires_at.astimezone(ZoneInfo(firm.timezone)) - timedelta(seconds=1)).date()
    subject = f"Documents needed by {due}: {request.title}"
    db.add(
        OutboxMessage(
            id=message_id,
            firm_id=firm_id,
            request_id=request.id,
            client_id=request.client_id,
            to_email=client.email,
            kind="request_initial",
            template_name="request_initial",
            template_context={
                "firm_name": firm.name,
                "staff_name": staff.full_name,
                "staff_email": staff.email,
                "client_name": client.display_name,
                "request_title": request.title,
                "due_date": due,
                "expires_on": _day(last_day),
                "items": list(titles),
            },
            idempotency_key=(
                f"request_initial:{request.id}" if first else f"portal_link:{message_id}"
            ),
            subject=subject,
            status="suppressed" if firm.is_demo else "queued",
        )
    )
    db.flush()
    return QueuedEmail(message_id=message_id, suppressed=firm.is_demo), expires_at


def _enforce_email_caps(firm_id: UUID, address: str) -> None:
    # Narrowest first: a capped firm must not use up what other firms share.
    enforce("email.link_firm", _FIRM_RATE, identity(str(firm_id)))
    local, _, domain = address.partition("@")
    # `jane+1@` and `jane+2@` reach the same inbox.
    enforce("email.link_address", _ADDRESS_RATE, identity(f"{local.split('+')[0]}@{domain}"))
    enforce("email.link_total", _TOTAL_RATE, identity("all"))


def _day(value: date) -> str:
    return f"{value.day} {value:%b %Y}"


def deliver(firm_id: UUID, message_id: UUID, sender: EmailSender | None = None) -> None:
    """Send one queued email; anything else is left alone, so running twice is safe.

    Raises `EmailError` for a failure worth retrying (the row stays `queued`). A refusal, an
    old row or a link that stopped working marks it `failed`. No lock or transaction is held
    while talking to the provider: a concurrent run sends the same idempotency key.
    """
    with tenant_session(firm_id) as db:
        outgoing = _prepare(db, firm_id, message_id)
    if outgoing is None:
        return
    try:
        (sender or get_email_sender()).send(outgoing)
    except EmailRejectedError as exc:
        with tenant_session(firm_id) as db:
            _finish(db, firm_id, message_id, status="failed", error=str(exc)[:500])
        log.warning("email_rejected", message_id=str(message_id), error=str(exc))
        return
    with tenant_session(firm_id) as db:
        _finish(db, firm_id, message_id, status="sent", sent_at=datetime.now(UTC))
    log.info("email_sent", message_id=str(message_id))


def _prepare(db: Session, firm_id: UUID, message_id: UUID) -> EmailMessage | None:
    row = db.execute(
        select(OutboxMessage).where(
            OutboxMessage.firm_id == firm_id, OutboxMessage.id == message_id
        )
    ).scalar_one_or_none()
    if row is None or row.status != "queued":
        return None
    now = datetime.now(UTC)
    token = portal_token(row.id)
    reason = None
    if now - row.created_at > GIVE_UP_AFTER:
        reason = "expired"
    elif not _link_still_works(db, row, token, now):
        reason = "link_no_longer_works"
    if reason is not None:
        _finish(db, firm_id, message_id, status="failed", error=reason)
        log.info("email_dropped", message_id=str(message_id), reason=reason)
        return None
    context = row.template_context
    rendered = render(
        row.template_name, context | {"subject": row.subject, "link": links.portal_url(token)}
    )
    name = f"{context['staff_name']} at {context['firm_name']} via ClientFlow"
    return EmailMessage(
        sender=format_sender(strip_control_characters(name), from_address()),
        to=row.to_email,
        subject=row.subject,
        text=rendered.text,
        html=rendered.html,
        idempotency_key=row.idempotency_key,
        reply_to=context["staff_email"],
    )


def _link_still_works(db: Session, row: OutboxMessage, token: str, now: datetime) -> bool:
    """Not replaced, revoked (cancel, email change) or expired, and the client not archived."""
    live = db.execute(
        select(PortalLink.id)
        .join(
            DocumentRequest,
            (DocumentRequest.firm_id == PortalLink.firm_id)
            & (DocumentRequest.id == PortalLink.request_id),
        )
        .join(
            Client,
            (Client.firm_id == DocumentRequest.firm_id) & (Client.id == DocumentRequest.client_id),
        )
        .join(Firm, Firm.id == PortalLink.firm_id)
        .where(
            PortalLink.firm_id == row.firm_id,
            PortalLink.token_hash == hash_token(token),
            PortalLink.revoked_at.is_(None),
            PortalLink.expires_at > now,
            Client.archived_at.is_(None),
            Firm.deleted_at.is_(None),
        )
    ).first()
    return live is not None


def _finish(db: Session, firm_id: UUID, message_id: UUID, **values: object) -> None:
    db.execute(
        update(OutboxMessage)
        .where(
            OutboxMessage.firm_id == firm_id,
            OutboxMessage.id == message_id,
            OutboxMessage.status == "queued",
        )
        .values(**values)
    )


def stale_queued(now: datetime) -> Sequence[tuple[UUID, UUID]]:
    """(firm, message) of queued emails whose task is gone, oldest first, across firms."""
    with system_session() as db:
        rows = db.execute(
            text("SELECT firm_id, message_id FROM stale_queued_emails(:before, :limit)"),
            {"before": now - STALE_AFTER, "limit": BATCH},
        ).all()
    return [(row.firm_id, row.message_id) for row in rows]
