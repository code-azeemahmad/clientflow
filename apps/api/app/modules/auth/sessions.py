"""Staff sessions (docs/security.md §2). Never imports FastAPI.

The raw token lives only in the `cf_session` cookie; the table holds its SHA-256. A session
ends 7 days after it starts, after 12 idle hours, when revoked, or when the user stops being a
member of the firm (`resolve_session` checks the last two). One that has not passed MFA ends 15
minutes after it starts: a stolen password alone buys a short session.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.core.db import system_session, tenant_session
from app.core.request_context import RequestMeta
from app.core.security import hash_token, new_token
from app.modules.auth.models import StaffSession
from app.modules.firms import service as firms_service
from app.modules.firms.models import MemberRole

SESSION_COOKIE = "cf_session"
ABSOLUTE_LIFETIME = timedelta(days=7)
IDLE_TIMEOUT = timedelta(hours=12)
PRE_MFA_LIFETIME = timedelta(minutes=15)  # from the start, however busy
# `last_seen_at` is only as precise as this, to spare a write on every request.
TOUCH_INTERVAL = timedelta(minutes=1)


@dataclass(frozen=True)
class StaffContext:
    """Who is calling, resolved server-side from the session cookie."""

    session_id: UUID
    user_id: UUID
    firm_id: UUID
    role: MemberRole
    mfa_verified: bool


def start(db: Session, user_id: UUID, firm_id: UUID, request_meta: RequestMeta) -> str:
    """Store a new session (MFA not yet passed) and return its raw token for the cookie."""
    raw, token_hash = new_token()
    now = datetime.now(UTC)
    db.add(
        StaffSession(
            user_id=user_id,
            firm_id=firm_id,
            token_hash=token_hash,
            created_at=now,
            last_seen_at=now,
            expires_at=now + ABSOLUTE_LIFETIME,
            ip=request_meta.ip,
            user_agent=request_meta.user_agent,
        )
    )
    return raw


def resolve(raw_token: str) -> StaffContext | None:
    """The live session behind a cookie, or None. Counts as activity."""
    now = datetime.now(UTC)
    with system_session() as db:
        found = db.execute(
            text(
                "SELECT session_id, user_id, firm_id, mfa_verified, expires_at"
                " FROM resolve_session(:token_hash)"
            ),
            {"token_hash": hash_token(raw_token)},
        ).one_or_none()
        if found is None or found.expires_at <= now:
            return None
        this_session = StaffSession.id == found.session_id
        created_at, last_seen_at = db.execute(
            select(StaffSession.created_at, StaffSession.last_seen_at).where(this_session)
        ).one()
        if now - last_seen_at >= IDLE_TIMEOUT:
            return None
        if not found.mfa_verified and now - created_at >= PRE_MFA_LIFETIME:
            return None
        if now - last_seen_at >= TOUCH_INTERVAL:
            db.execute(update(StaffSession).where(this_session).values(last_seen_at=now))
    with tenant_session(found.firm_id) as db:
        role = firms_service.member_role(db, found.firm_id, found.user_id)
    if role is None:
        return None
    return StaffContext(
        found.session_id, found.user_id, found.firm_id, role, mfa_verified=found.mfa_verified
    )


def revoke(db: Session, session_id: UUID) -> None:
    db.execute(
        update(StaffSession)
        .where(StaffSession.id == session_id, StaffSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


def revoke_all_for_user(db: Session, user_id: UUID) -> None:
    """End every live session of a user, in every firm (password reset)."""
    db.execute(
        update(StaffSession)
        .where(StaffSession.user_id == user_id, StaffSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


def revoke_for_user_in_firm(db: Session, user_id: UUID, firm_id: UUID) -> None:
    """End a user's live sessions in one firm (member removal)."""
    db.execute(
        update(StaffSession)
        .where(
            StaffSession.user_id == user_id,
            StaffSession.firm_id == firm_id,
            StaffSession.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
    )


def revoke_token(db: Session, raw_token: str) -> None:
    """End the session behind a cookie, whoever it belongs to (the cookie is being replaced)."""
    db.execute(
        update(StaffSession)
        .where(StaffSession.token_hash == hash_token(raw_token), StaffSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


def rotate_after_mfa(db: Session, session_id: UUID) -> str | None:
    """Mark a session as having passed MFA under a new token; the old cookie stops working.

    Its start and absolute expiry stay. None if the session was revoked, already passed, or is
    past its pre-MFA lifetime (it may have been resolved just before that ran out).
    """
    raw, token_hash = new_token()
    started_after = datetime.now(UTC) - PRE_MFA_LIFETIME
    rotated = db.execute(
        update(StaffSession)
        .where(
            StaffSession.id == session_id,
            StaffSession.revoked_at.is_(None),
            StaffSession.mfa_verified.is_(False),
            StaffSession.created_at > started_after,
        )
        .values(token_hash=token_hash, mfa_verified=True)
        .returning(StaffSession.id)
    ).scalar_one_or_none()
    return None if rotated is None else raw
