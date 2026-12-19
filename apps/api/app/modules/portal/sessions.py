"""Client portal sessions (docs/security.md §3, FR-PORT-01/02). Never imports FastAPI.

A link token is exchanged for a session only by `POST /portal/session` (a GET never creates
one: mail scanners prefetch links). The session lives in the `cf_portal` cookie, slides by 2 h
on use up to 12 h from its start (CHECK `ck_portal_sessions_max_lifetime`), and is scoped to
one request. Staff previews (`created_by_staff`) never slide. Every failure to start or
resolve a session looks the same to the caller.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import Row, delete, func, select, text, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db import system_session, tenant_session
from app.core.errors import ForbiddenError, NotFoundError, UnauthenticatedError
from app.core.request_context import RequestMeta
from app.core.security import hash_token, new_token
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.firms.models import Firm
from app.modules.portal.models import PortalLink, PortalSession
from app.modules.requests.models import DocumentRequest

SLIDING_LIFETIME = timedelta(hours=2)
ABSOLUTE_LIFETIME = timedelta(hours=12)  # the database CHECK caps client sessions at this
SLIDE_STEP = timedelta(minutes=1)  # extend at most once a minute: not a write per call
PURGE_BATCH = 1000
MAX_PURGE_BATCHES = 50  # 50 000 rows a run
# What `secrets.token_urlsafe(32)` makes: anything else is refused before hashing.
log = structlog.get_logger()
_TOKEN_SHAPE = re.compile(r"[A-Za-z0-9_-]{43}")


class PortalLinkInvalidError(NotFoundError):
    """Unknown, expired, revoked, or for a request the client cannot open: all look alike."""

    default_detail = "This link is not valid any more. Ask your accountant for a new one."


@dataclass(frozen=True)
class PortalContext:
    """Who is calling a portal route, resolved server-side from the `cf_portal` cookie."""

    session_id: UUID
    firm_id: UUID
    request_id: UUID
    link_id: UUID | None  # None for a staff preview
    client_id: UUID

    @property
    def is_preview(self) -> bool:
        return self.link_id is None


class PortalSessionError(UnauthenticatedError):
    default_detail = "Your session has ended. Open the link from your email again."


class PreviewReadOnlyError(ForbiddenError):
    code = "preview_read_only"
    default_detail = "This is a preview: clients upload here, staff cannot."


def require_client(portal: PortalContext) -> UUID:
    """The session's link, for a write: previews are read-only (security.md §3)."""
    if portal.link_id is None:
        raise PreviewReadOnlyError
    return portal.link_id


def lock_live_link(db: Session, portal: PortalContext) -> None:
    """Check again, under a lock, that the session's link still works: it may have been
    replaced or revoked since the cookie was resolved. Every portal write calls this after
    locking the request (lock order request -> link). FOR SHARE waits for a revoke in
    progress; a revoke that comes later waits for this write."""
    live = db.execute(
        select(PortalLink.id)
        .where(
            PortalLink.firm_id == portal.firm_id,
            PortalLink.id == require_client(portal),
            PortalLink.revoked_at.is_(None),
            PortalLink.expires_at > func.now(),
        )
        .with_for_update(read=True)
    ).scalar_one_or_none()
    if live is None:
        raise PortalSessionError


def audit_client(  # noqa: PLR0913 - what audit.record needs
    db: Session,
    portal: PortalContext,
    action: AuditAction,
    entity: Entity,
    request_meta: RequestMeta,
    *,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Record what a client did, with the link and the visit it came through."""
    record(
        db,
        portal.firm_id,
        Actor.client(portal.client_id),
        action,
        entity,
        metadata={
            "request_id": str(portal.request_id),
            **_came_through(require_client(portal), portal.session_id),
            **(metadata or {}),
        },
        request_meta=request_meta,
    )


def _came_through(link_id: UUID, session_id: UUID) -> dict[str, str]:
    # `visit_id` is the portal session's id: the audit log redacts keys named "session".
    return {"link_id": str(link_id), "visit_id": str(session_id)}


@dataclass(frozen=True)
class StartedSession:
    token: str  # raw, for the cookie only
    firm_name: str
    request_title: str


def well_formed(raw_token: str) -> bool:
    return _TOKEN_SHAPE.fullmatch(raw_token) is not None


def start(raw_token: str, request_meta: RequestMeta) -> StartedSession:
    """Exchange a link token for a new portal session (`404` for any unusable link)."""
    if not well_formed(raw_token):
        raise PortalLinkInvalidError
    with system_session() as db:
        found = db.execute(
            text("SELECT link_id, firm_id, client_id FROM resolve_portal_token(:h)"),
            {"h": hash_token(raw_token)},
        ).one_or_none()
    if found is None:
        raise PortalLinkInvalidError
    with tenant_session(found.firm_id) as db:
        # Lock order request -> link, as rotate and cancel (and a request delete) take them.
        db.execute(
            select(DocumentRequest.id)
            .join(
                PortalLink,
                (PortalLink.firm_id == DocumentRequest.firm_id)
                & (PortalLink.request_id == DocumentRequest.id),
            )
            .where(PortalLink.firm_id == found.firm_id, PortalLink.id == found.link_id)
            .with_for_update(read=True, key_share=True, of=DocumentRequest)
        )
        # Re-checked under the row lock: a rotate or cancel since the lookup wins.
        request_id = db.execute(
            update(PortalLink)
            .where(
                PortalLink.firm_id == found.firm_id,
                PortalLink.id == found.link_id,
                PortalLink.revoked_at.is_(None),
                PortalLink.expires_at > func.now(),
            )
            .values(last_used_at=func.now(), use_count=PortalLink.use_count + 1)
            .returning(PortalLink.request_id)
        ).scalar_one_or_none()
        if request_id is None:
            raise PortalLinkInvalidError
        token, token_hash = new_token()
        now = datetime.now(UTC)
        session = PortalSession(
            firm_id=found.firm_id,
            request_id=request_id,
            link_id=found.link_id,
            token_hash=token_hash,
            created_at=now,  # one clock with expires_at: the CHECK compares them
            expires_at=now + SLIDING_LIFETIME,
            ip=request_meta.ip,
            user_agent=request_meta.user_agent,
        )
        db.add(session)
        db.flush()
        record(
            db,
            found.firm_id,
            Actor.client(found.client_id),
            AuditAction.PORTAL_SESSION_STARTED,
            Entity("request", request_id),
            metadata=_came_through(found.link_id, session.id),
            request_meta=request_meta,
        )
        firm_name, title = db.execute(
            select(Firm.name, DocumentRequest.title)
            .join(DocumentRequest, DocumentRequest.firm_id == Firm.id)
            .where(Firm.id == found.firm_id, DocumentRequest.id == request_id)
        ).one()
    return StartedSession(token=token, firm_name=firm_name, request_title=title)


def resolve(raw_token: str) -> PortalContext | None:
    """The live portal session behind a cookie, or None. A client session slides."""
    if not well_formed(raw_token):
        return None
    found = _lookup(raw_token)
    if found is None:
        return None
    with tenant_session(found.firm_id) as db:
        row = db.execute(
            select(
                PortalSession.request_id,
                PortalSession.link_id,
                PortalSession.created_at,
                PortalSession.expires_at,
                DocumentRequest.client_id,
            )
            .join(
                DocumentRequest,
                (DocumentRequest.firm_id == PortalSession.firm_id)
                & (DocumentRequest.id == PortalSession.request_id),
            )
            .where(
                PortalSession.firm_id == found.firm_id,
                PortalSession.id == found.portal_session_id,
            )
        ).one_or_none()
        if row is None:  # deleted (logout) since the lookup
            return None
        if row.link_id is not None:
            _slide(db, found.firm_id, found.portal_session_id, row.created_at, row.expires_at)
    return PortalContext(
        session_id=found.portal_session_id,
        firm_id=found.firm_id,
        request_id=row.request_id,
        link_id=row.link_id,
        client_id=row.client_id,
    )


def _lookup(raw_token: str) -> Row[Any] | None:
    """The live session's `portal_session_id` and `firm_id` (before any firm is known)."""
    with system_session() as db:
        return db.execute(
            text("SELECT portal_session_id, firm_id FROM resolve_portal_session(:h)"),
            {"h": hash_token(raw_token)},
        ).one_or_none()


def _slide(
    db: Session, firm_id: UUID, session_id: UUID, created_at: datetime, expires_at: datetime
) -> None:
    now = datetime.now(UTC)
    target = min(now + SLIDING_LIFETIME, created_at + ABSOLUTE_LIFETIME)
    if target - expires_at < SLIDE_STEP:
        return
    db.execute(
        update(PortalSession)
        .where(
            PortalSession.firm_id == firm_id,
            PortalSession.id == session_id,
            PortalSession.expires_at < target,
            PortalSession.expires_at > func.now(),  # never revive one that just expired
        )
        .values(expires_at=target)
    )


def end(portal: PortalContext) -> None:
    """Log out: the session row goes (the cookie is cleared by the caller)."""
    with tenant_session(portal.firm_id) as db:
        db.execute(
            delete(PortalSession).where(
                PortalSession.firm_id == portal.firm_id, PortalSession.id == portal.session_id
            )
        )


def end_token(raw_token: str) -> None:
    """End the session behind a cookie being replaced, if it is still live."""
    portal = resolve(raw_token)
    if portal is not None:
        end(portal)


def end_preview(raw_token: str) -> None:
    """End the staff preview behind a browser's portal cookie, whoever opened it: somebody is
    signing in there. A client's own session is left alone."""
    if not well_formed(raw_token):
        return
    found = _lookup(raw_token)
    if found is None:
        return
    with tenant_session(found.firm_id) as db:
        db.execute(
            delete(PortalSession).where(
                PortalSession.firm_id == found.firm_id,
                PortalSession.id == found.portal_session_id,
                PortalSession.created_by_staff.is_not(None),
            )
        )


def end_staff_previews(db: Session, firm_id: UUID, user_id: UUID) -> None:
    """Delete a staff member's previews in the transaction's firm (sign-in, logout, password
    reset)."""
    db.execute(
        delete(PortalSession).where(
            PortalSession.firm_id == firm_id, PortalSession.created_by_staff == user_id
        )
    )


def purge_expired(before: datetime, batch: int = PURGE_BATCH) -> tuple[int, int]:
    """Delete one batch of sessions that expired before `before`, firm by firm.

    Returns (found, deleted). A firm whose delete fails is logged and skipped, so it cannot
    block every other firm's cleanup.
    """
    with system_session() as db:
        rows = db.execute(
            text("SELECT firm_id, portal_session_id FROM expired_portal_sessions(:b, :n)"),
            {"b": before, "n": batch},
        ).all()
    by_firm: dict[UUID, list[UUID]] = {}
    for row in rows:
        by_firm.setdefault(row.firm_id, []).append(row.portal_session_id)
    deleted = 0
    for firm_id, ids in by_firm.items():
        try:
            with tenant_session(firm_id) as db:
                gone = db.scalars(
                    delete(PortalSession)
                    .where(
                        PortalSession.firm_id == firm_id,
                        PortalSession.id.in_(ids),
                        PortalSession.expires_at < before,  # not one that slid meanwhile
                    )
                    .returning(PortalSession.id)
                ).all()
                deleted += len(gone)
        except SQLAlchemyError:
            log.exception("portal_session_purge_failed", firm_id=str(firm_id))
    return len(rows), deleted


def purge_all_expired(before: datetime, max_batches: int = MAX_PURGE_BATCHES) -> int:
    """Batch after batch until none is full, nothing could be deleted, or the cap; the total
    deleted (anything left goes on the next run)."""
    total = 0
    for _ in range(max_batches):
        found, deleted = purge_expired(before)
        total += deleted
        if found < PURGE_BATCH or deleted == 0:
            break
    return total
