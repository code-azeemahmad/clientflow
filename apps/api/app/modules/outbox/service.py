"""The email outbox: write the row with the change it announces, send it from a task
(docs/security.md §3, decision D-42). Never imports FastAPI.

A portal link email stores no token. `queue_link_email` issues the link for
`portal_token(message.id)`, and `deliver` derives the same token again, so every retry sends an
identical message and the raw token is never at rest. Emails about a review ("please replace",
"all done") carry the request's live link instead: see `outbox/review.py` (D-43).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.core.db import system_session, tenant_session
from app.core.errors import RateLimitedError, UpstreamUnavailableError
from app.core.plans import (
    AUTOMATIC_EMAIL_PER_FIRM_RATE,
    AUTOMATIC_EMAIL_TOTAL_RATE,
    LINK_EMAIL_PER_ADDRESS_RATE,
    LINK_EMAIL_PER_FIRM_RATE,
    LINK_EMAIL_TOTAL_RATE,
)
from app.core.ratelimit import Check, enforce_all, identity, parse_rate
from app.core.request_context import strip_control_characters
from app.core.security import hash_token, portal_token
from app.integrations.email import from_address, get_email_sender
from app.integrations.email.base import (
    EmailMessage,
    EmailQuotaError,
    EmailRejectedError,
    EmailSender,
    format_sender,
    list_unsubscribe,
)
from app.integrations.email.render import render
from app.modules.auth.models import User
from app.modules.clients.models import Client
from app.modules.firms.models import Firm, Membership
from app.modules.outbox import review
from app.modules.outbox.models import EmailKind, NotSentReason, OutboxMessage
from app.modules.portal import links
from app.modules.portal.models import PortalLink
from app.modules.reminders.schedule import is_working_time
from app.modules.requests.models import DocumentRequest, RequestItem

log = structlog.get_logger()

# A queued row this old has lost its task (the retries take about five minutes).
STALE_AFTER = timedelta(minutes=15)
# Past this it is not worth sending, and Resend has forgotten the idempotency key.
GIVE_UP_AFTER = timedelta(hours=24)
# An automatic reminder waits for working hours: one delayed on a Friday goes out on Monday.
GIVE_UP_REMINDER_AFTER = timedelta(days=4)
BATCH = 200
# Staff often reject several items in a row: the client gets one email about all of them.
# Shorter than STALE_AFTER, or the sweep would send it first.
COLLECT_REJECTIONS_FOR = timedelta(minutes=5)

_ADDRESS_RATE = parse_rate(LINK_EMAIL_PER_ADDRESS_RATE)
_FIRM_RATE = parse_rate(LINK_EMAIL_PER_FIRM_RATE)
_TOTAL_RATE = parse_rate(LINK_EMAIL_TOTAL_RATE)
_AUTOMATIC_FIRM_RATE = parse_rate(AUTOMATIC_EMAIL_PER_FIRM_RATE)
_AUTOMATIC_TOTAL_RATE = parse_rate(AUTOMATIC_EMAIL_TOTAL_RATE)


@dataclass(frozen=True)
class QueuedEmail:
    message_id: UUID
    # suppressed: demo firms, stored and never sent; failed: past the daily caps
    status: Literal["queued", "suppressed", "failed"]
    delay: timedelta = timedelta(0)


@dataclass(frozen=True)
class _Parties:
    """Who an email is from and to, as they were when it was queued."""

    to_email: str
    is_demo: bool
    timezone: str
    context: dict[str, str]


def queue_link_email(  # noqa: PLR0913 - the email and who or what sends it
    db: Session,
    request: DocumentRequest,
    sender_user_id: UUID,
    now: datetime,
    *,
    first: bool,
    automatic: bool = False,
) -> tuple[QueuedEmail, datetime]:
    """Issue the request's new portal link and store the email carrying it. Call with the
    client and request rows locked; after the commit, enqueue `emails.send` unless suppressed.
    Raises `RateLimitError` past the daily caps (demo firms send nothing and are exempt)."""
    firm_id = request.firm_id
    parties = _parties(db, request, sender_user_id)
    if not parties.is_demo:
        _enforce_email_caps(firm_id, parties.to_email, automatic=automatic)

    message_id = uuid4()
    expires_at = links.issue_link(db, request, portal_token(message_id), now)
    titles = db.scalars(
        select(RequestItem.title)
        .where(RequestItem.firm_id == firm_id, RequestItem.request_id == request.id)
        .order_by(RequestItem.position)
    ).all()
    due = _day(request.due_date)
    # The link expires at midnight starting the next day, so name the last day it works.
    last_day = (expires_at.astimezone(ZoneInfo(parties.timezone)) - timedelta(seconds=1)).date()
    subject = f"Documents needed by {due}: {request.title}"
    db.add(
        OutboxMessage(
            id=message_id,
            firm_id=firm_id,
            request_id=request.id,
            client_id=request.client_id,
            to_email=parties.to_email,
            kind="request_initial",
            template_name="request_initial",
            template_context=parties.context
            | {
                "due_date": due,
                "expires_on": _day(last_day),
                "items": list(titles),
            },
            idempotency_key=(
                f"request_initial:{request.id}" if first else f"portal_link:{message_id}"
            ),
            subject=subject,
            status="suppressed" if parties.is_demo else "queued",
        )
    )
    db.flush()
    queued = QueuedEmail(message_id, "suppressed" if parties.is_demo else "queued")
    return queued, expires_at


def queue_rejection(
    db: Session, request: DocumentRequest, item: RequestItem, sender_user_id: UUID
) -> QueuedEmail | None:
    """Tell the client an item needs replacing (FR-REQ-06), in the email still collecting this
    request's rejections (None: it is already on its way) or a new one. Call with the request
    row locked, then `dispatch` after the commit."""
    address = select(Client.email).where(
        Client.firm_id == request.firm_id, Client.id == request.client_id
    )
    collecting = db.scalars(
        select(OutboxMessage)
        .where(
            OutboxMessage.firm_id == request.firm_id,
            OutboxMessage.request_id == request.id,
            OutboxMessage.kind == "item_rejected",
            OutboxMessage.status == "queued",
            # One for an address changed since will not be sent.
            OutboxMessage.to_email == address.scalar_subquery(),
            # No items yet: no attempt has fixed what it says.
            ~OutboxMessage.template_context.op("?", is_comparison=True)("items"),
        )
        .order_by(OutboxMessage.created_at)
        .limit(1)
        .with_for_update()
    ).one_or_none()
    if collecting is not None:
        context = collecting.template_context
        ids = [*(i for i in context["item_ids"] if i != str(item.id)), str(item.id)]
        collecting.template_context = context | {"item_ids": ids}
        db.flush()
        return None
    return _queue_review_email(
        db,
        request,
        sender_user_id,
        "item_rejected",
        subject=review.rejected_subject([item], request.title),
        content={"item_ids": [str(item.id)]},
        # Never sent, so never settled: keep what it would have said for the outbox page.
        unsent_content={"items": review.listed_items([item])},
        delay=COLLECT_REJECTIONS_FOR,
    )


def queue_completion(db: Session, request: DocumentRequest, sender_user_id: UUID) -> QueuedEmail:
    """Tell the client everything is in. Once per request: `complete` is final."""
    return _queue_review_email(
        db,
        request,
        sender_user_id,
        "request_complete",
        subject=f"All done: {request.title}",
    )


def queue_reminder(
    db: Session,
    request: DocumentRequest,
    sender_user_id: UUID,
    now: datetime,
    *,
    number: int | None = None,
) -> QueuedEmail:
    """Remind the client of what is missing; `number` for an automatic reminder, which is sent
    in working hours only and once per number. Raises `RateLimitedError` past the daily caps,
    `UpstreamUnavailableError` when they cannot be checked. Call with the client and request
    rows locked, then `dispatch` after the commit."""
    parties = _parties(db, request, sender_user_id)
    if not parties.is_demo:
        _enforce_email_caps(request.firm_id, parties.to_email, automatic=number is not None)
    items = review.outstanding_items(db, request)
    today = now.astimezone(ZoneInfo(parties.timezone)).date()
    return _store(
        db,
        request,
        parties,
        "reminder",
        subject=review.reminder_subject(items, request.title),
        content={
            "due_date": _day(request.due_date),
            "overdue": request.due_date < today,
            "automatic": number is not None,
        },
        unsent_content={"items": review.listed_items(items)},
        idempotency_key=f"reminder:{request.id}:{number}" if number is not None else None,
    )


def _queue_review_email(  # noqa: PLR0913 - the row's own parts
    db: Session,
    request: DocumentRequest,
    sender_user_id: UUID,
    kind: EmailKind,
    *,
    subject: str,
    content: dict[str, Any] | None = None,
    unsent_content: dict[str, Any] | None = None,
    delay: timedelta = timedelta(0),
) -> QueuedEmail:
    """Past the daily caps the review still counts: the email is stored as `failed` (owner
    2026-12-19)."""
    parties = _parties(db, request, sender_user_id)
    error = None if parties.is_demo else _cap_error(request.firm_id, parties.to_email)
    return _store(
        db,
        request,
        parties,
        kind,
        subject=subject,
        content=content,
        unsent_content=unsent_content,
        delay=delay,
        error=error,
    )


def _store(  # noqa: PLR0913 - the row's own parts
    db: Session,
    request: DocumentRequest,
    parties: _Parties,
    kind: EmailKind,
    *,
    subject: str,
    content: dict[str, Any] | None = None,
    unsent_content: dict[str, Any] | None = None,
    delay: timedelta = timedelta(0),
    error: NotSentReason | None = None,
    idempotency_key: str | None = None,
) -> QueuedEmail:
    """The row of an email whose content `review.settle` fixes when it is sent. With `error`,
    or for a demo firm, it never is."""
    message_id = uuid4()
    queued = QueuedEmail(
        message_id, "suppressed" if parties.is_demo else "failed" if error else "queued", delay
    )
    if error is not None:
        log.warning("email_not_queued", message_id=str(message_id), kind=kind, reason=error)
    context = parties.context | (content or {})
    if queued.status != "queued":
        context |= unsent_content or {}
    db.add(
        OutboxMessage(
            id=message_id,
            firm_id=request.firm_id,
            request_id=request.id,
            client_id=request.client_id,
            to_email=parties.to_email,
            kind=kind,
            template_name=kind,
            template_context=context,
            idempotency_key=idempotency_key or f"{kind}:{message_id}",
            subject=subject,
            status=queued.status,
            error=error,
        )
    )
    db.flush()
    return queued


def _parties(db: Session, request: DocumentRequest, sender_user_id: UUID) -> _Parties:
    firm = db.execute(
        select(Firm.name, Firm.is_demo, Firm.timezone).where(Firm.id == request.firm_id)
    ).one()
    client = db.execute(
        select(Client.display_name, Client.email).where(
            Client.firm_id == request.firm_id, Client.id == request.client_id
        )
    ).one()
    staff = db.execute(select(User.full_name, User.email).where(User.id == sender_user_id)).one()
    return _Parties(
        to_email=client.email,
        is_demo=firm.is_demo,
        timezone=firm.timezone,
        context={
            "firm_name": firm.name,
            "staff_id": str(sender_user_id),
            "staff_name": staff.full_name,
            "staff_email": staff.email,
            "client_name": client.display_name,
            "request_title": request.title,
        },
    )


def dispatch(firm_id: UUID, queued: QueuedEmail | None) -> None:
    """After the commit. Only `queued` emails have a task; a broker outage is logged, and the
    stale sweep sends the row later."""
    if queued is None or queued.status != "queued":
        return
    # Imported here: the API imports task modules only to enqueue (no broker at import).
    from app.workers.tasks.emails import enqueue_email  # noqa: PLC0415

    enqueue_email(firm_id, queued.message_id, queued.delay)


def _cap_error(firm_id: UUID, address: str) -> NotSentReason | None:
    try:
        _enforce_email_caps(firm_id, address)
    except RateLimitedError:
        return "daily_email_limit"
    except UpstreamUnavailableError:  # the caps fail closed
        return "email_limits_unavailable"
    return None


def _enforce_email_caps(firm_id: UUID, address: str, *, automatic: bool = False) -> None:
    """`automatic`: no staff member asked for this email now, so lower caps apply as well."""
    # All or none: an email one cap refuses must not use up the others.
    local, _, domain = address.partition("@")
    # `jane+1@` and `jane+2@` reach the same inbox.
    inbox = identity(f"{local.split('+')[0]}@{domain}")
    checks = [
        Check("email.link_firm", _FIRM_RATE, identity(str(firm_id))),
        Check("email.link_address", _ADDRESS_RATE, inbox),
        Check("email.link_total", _TOTAL_RATE, identity("all")),
    ]
    if automatic:
        checks += [
            Check("email.automatic_firm", _AUTOMATIC_FIRM_RATE, identity(str(firm_id))),
            Check("email.automatic_total", _AUTOMATIC_TOTAL_RATE, identity("all")),
        ]
    enforce_all(checks)


def _day(value: date) -> str:
    return f"{value.day} {value:%b %Y}"


def deliver(firm_id: UUID, message_id: UUID, sender: EmailSender | None = None) -> None:
    """Send one queued email; anything else is left alone, so running twice is safe.

    Raises `EmailError` for a failure worth retrying (the row stays `queued`). A refusal, an
    old row or a link that stopped working marks it `failed`; a used-up daily quota leaves it
    `queued` for the sweep, until it is too old. No lock or transaction is held
    while talking to the provider: a concurrent run sends the same idempotency key.
    """
    with tenant_session(firm_id) as db:
        outgoing = _prepare(db, firm_id, message_id)
    if outgoing is None:
        return
    try:
        (sender or get_email_sender()).send(outgoing)
    except EmailQuotaError as exc:
        log.warning("email_quota_used_up", message_id=str(message_id), error=str(exc))
        return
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
    token = _token_or_dropped(db, row, now)
    db.refresh(row, with_for_update=True)  # a concurrent run must send the same content
    if token is None or row.status != "queued":
        return None
    if isinstance(token, review.Dropped):
        _finish(db, firm_id, message_id, status=token.status, error=token.reason)
        log.info("email_dropped", message_id=str(message_id), reason=token.reason)
        return None
    if "can_reply" not in row.template_context:
        # A member removed since gets no replies from the practice's clients. Decided by the
        # first attempt: a retry with other content is refused under the same key.
        can_reply = is_member(db, firm_id, UUID(row.template_context["staff_id"]))
        row.template_context = row.template_context | {"can_reply": can_reply}
        db.flush()
    context = row.template_context
    rendered = render(
        row.template_name,
        context | {"subject": row.subject, "link": links.portal_url(token)},
    )
    name = f"{context['staff_name']} at {context['firm_name']} via ClientFlow"
    return EmailMessage(
        sender=format_sender(strip_control_characters(name), from_address()),
        to=row.to_email,
        subject=row.subject,
        text=rendered.text,
        html=rendered.html,
        idempotency_key=row.idempotency_key,
        reply_to=context["staff_email"] if context["can_reply"] else None,
        # Shown as "Unsubscribe": it writes to the staff member, who can stop the reminders.
        unsubscribe=(
            list_unsubscribe(context["staff_email"], context["request_title"])
            if row.kind == "reminder" and context["can_reply"]
            else None
        ),
    )


def _token_or_dropped(
    db: Session, row: OutboxMessage, now: datetime
) -> str | review.Dropped | None:
    automatic = bool(row.template_context.get("automatic"))
    if now - row.created_at > (GIVE_UP_REMINDER_AFTER if automatic else GIVE_UP_AFTER):
        return review.Dropped("failed", "expired")
    if automatic and not is_working_time(
        now, db.execute(select(Firm.timezone).where(Firm.id == row.firm_id)).scalar_one()
    ):
        return None  # delayed past closing time: stays queued, and the sweep tries again
    if row.kind in review.SETTLED_KINDS:
        return review.settle(db, row, now)
    token = portal_token(row.id)
    if not _link_still_works(db, row, token, now):
        return review.Dropped("failed", "link_no_longer_works")
    return token


def is_member(db: Session, firm_id: UUID, user_id: UUID) -> bool:
    found = db.execute(
        select(Membership.user_id).where(
            Membership.firm_id == firm_id, Membership.user_id == user_id
        )
    ).first()
    return found is not None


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
