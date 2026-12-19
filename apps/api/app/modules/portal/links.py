"""Portal links and staff previews (docs/security.md §3). Never imports FastAPI.

A link is the client's way in: `/p/{token}`, a 256-bit token whose SHA-256 is the only thing
stored. The raw token is derived from the outbox email that carries it
(`core.security.portal_token`) and only ever appears in that email: never stored, returned to
staff or logged. A request has at most one unrevoked link (partial unique index): issuing a
new one revokes the old in the same transaction, which also ends every portal session made
from it (`resolve_portal_session` requires a live link).

Callers hold the request row lock (and, for issuing, the client row lock) so a concurrent
rotate, cancel or client email change is serialised (lock order: firm -> memberships ->
client -> request -> links).
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Select, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError
from app.core.request_context import RequestMeta
from app.core.security import hash_token, new_token
from app.modules.firms.models import Firm
from app.modules.portal.models import PortalLink, PortalSession
from app.modules.requests.models import DocumentRequest

LINK_GRACE = timedelta(days=14)  # a link lives until the due date + 14 days (security.md §3)
PREVIEW_LIFETIME = timedelta(hours=2)  # absolute, no sliding (database CHECK caps it at 2 h)
_LIVE_LINK_INDEX = "uq_portal_links_live_request"


class LinkConflictError(ConflictError):
    code = "link_conflict"
    default_detail = "The portal link changed at the same time. Try again."


def portal_url(raw_token: str) -> str:
    base = str(get_settings().app_base_url).rstrip("/")
    return f"{base}/p/{raw_token}"


def link_expiry(db: Session, firm_id: UUID, due_date: date) -> datetime:
    """End of the day `LINK_GRACE` after the due date, in the firm's time zone.

    A due date already past counts from today, so a link issued for an overdue request still
    gives the client the full grace period.
    """
    timezone = ZoneInfo(db.execute(select(Firm.timezone).where(Firm.id == firm_id)).scalar_one())
    start = max(due_date, datetime.now(timezone).date())
    last_day = start + LINK_GRACE
    return datetime.combine(last_day + timedelta(days=1), time.min, timezone).astimezone(UTC)


def revoke_links(
    db: Session, firm_id: UUID, request_ids: Sequence[UUID] | Select[UUID], now: datetime
) -> None:
    """Revoke every unrevoked link of these requests (ids, or a query giving them), expired
    ones included: the partial unique index counts them too."""
    if not isinstance(request_ids, Select) and not request_ids:
        return
    db.execute(
        update(PortalLink)
        .where(
            PortalLink.firm_id == firm_id,
            PortalLink.request_id.in_(request_ids),
            PortalLink.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )


def revoke_client_links(db: Session, firm_id: UUID, client_id: UUID, now: datetime) -> None:
    """Revoke the links of all the client's requests (their email address changed)."""
    request_ids = select(DocumentRequest.id).where(
        DocumentRequest.firm_id == firm_id, DocumentRequest.client_id == client_id
    )
    revoke_links(db, firm_id, request_ids, now)


def issue_link(db: Session, request: DocumentRequest, raw_token: str, now: datetime) -> datetime:
    """Replace the request's link with one for `raw_token`; returns its expiry. Call with the
    request row locked."""
    revoke_links(db, request.firm_id, [request.id], now)
    expires_at = link_expiry(db, request.firm_id, request.due_date)
    try:
        with db.begin_nested():
            db.add(
                PortalLink(
                    firm_id=request.firm_id,
                    request_id=request.id,
                    token_hash=hash_token(raw_token),
                    expires_at=expires_at,
                )
            )
            db.flush()
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) == _LIVE_LINK_INDEX:
            raise LinkConflictError from None
        raise
    return expires_at


def live_link_hash(db: Session, request: DocumentRequest, now: datetime) -> bytes | None:
    """The token hash of the request's working link, if it has one."""
    return db.execute(
        select(PortalLink.token_hash).where(
            PortalLink.firm_id == request.firm_id,
            PortalLink.request_id == request.id,
            PortalLink.revoked_at.is_(None),
            PortalLink.expires_at > now,
        )
    ).scalar_one_or_none()


def move_link_expiry(db: Session, request: DocumentRequest) -> None:
    """The due date changed: the live link follows it (an expired link is not revived)."""
    db.execute(
        update(PortalLink)
        .where(
            PortalLink.firm_id == request.firm_id,
            PortalLink.request_id == request.id,
            PortalLink.revoked_at.is_(None),
            PortalLink.expires_at > datetime.now(UTC),
        )
        .values(expires_at=link_expiry(db, request.firm_id, request.due_date))
    )


def start_preview(
    db: Session, request: DocumentRequest, user_id: UUID, request_meta: RequestMeta
) -> str:
    """A read-only portal session for a staff member ("Open as client"); returns the raw
    token for the `cf_portal` cookie. The caller checked the member and the request."""
    raw, token_hash = new_token()
    now = datetime.now(UTC)
    db.add(
        PortalSession(
            firm_id=request.firm_id,
            request_id=request.id,
            created_by_staff=user_id,
            token_hash=token_hash,
            # Both from one clock: the CHECK compares them (created_at + 2 h).
            created_at=now,
            expires_at=now + PREVIEW_LIFETIME,
            ip=request_meta.ip,
            user_agent=request_meta.user_agent,
        )
    )
    db.flush()
    return raw
