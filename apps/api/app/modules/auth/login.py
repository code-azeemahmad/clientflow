"""Log in and out (docs/security.md §2). Never imports FastAPI.

Every refusal is the same 401: unknown address, wrong password, unverified or locked account.
Otherwise login would tell which addresses have accounts, or that a password guess was right.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

import structlog
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db import system_session, tenant_session
from app.core.errors import UnauthenticatedError
from app.core.ratelimit import enforce, identity, parse_rate
from app.core.request_context import RequestMeta
from app.core.security import hash_password, password_needs_rehash, verify_password
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.auth import lockout, sessions
from app.modules.auth.models import User
from app.modules.auth.schemas import LoginRequest
from app.modules.auth.sessions import StaffContext
from app.modules.firms import service as firms_service
from app.modules.portal import sessions as portal_sessions

_PER_CLIENT_AND_EMAIL_LIMIT = parse_rate("10/15m")

log = structlog.get_logger()


@dataclass(frozen=True)
class LoggedIn:
    token: str = field(repr=False)  # raw, for the cookie only
    mfa_enrolled: bool


def log_in(
    data: LoginRequest,
    request_meta: RequestMeta,
    *,
    client: str,
    previous_token: str | None = None,
    portal_token: str | None = None,
) -> LoggedIn:
    """Check the password and open a session that still has to pass MFA.

    `previous_token` is the session cookie the browser already held; a successful login ends it.
    `portal_token` is its portal cookie: a staff preview left open there ends too, whoever
    opened it.
    """
    enforce("auth.login_email", _PER_CLIENT_AND_EMAIL_LIMIT, identity(client, data.email))
    password = data.password.get_secret_value()
    with system_session() as db:
        found = db.execute(
            select(User.id, User.password_hash).where(User.email == data.email)
        ).one_or_none()
        firm_id = None if found is None else firms_service.first_firm_of(db, found.id)
    # Always run, even with no account, and outside any transaction (argon2 is slow).
    matched = verify_password(None if found is None else found.password_hash, password)
    if found is None or firm_id is None:
        raise _bad_credentials()

    logged_in, current_hash = None, None
    with tenant_session(firm_id) as db:
        # Locked and re-read, so parallel guesses are judged one after another.
        user = db.execute(select(User).where(User.id == found.id).with_for_update()).scalar_one()
        if matched and user.password_hash != found.password_hash:
            # Changed meanwhile: upgraded by a parallel login, or replaced by a reset.
            matched = verify_password(user.password_hash, password)
        refusal = _refusal(user, matched=matched)
        if refusal is None:
            if previous_token:
                sessions.revoke_token(db, previous_token)
            portal_sessions.end_staff_previews(db, firm_id, user.id)
            logged_in = _open_session(db, firm_id, user, request_meta)
            current_hash = user.password_hash
        else:
            _record_refusal(db, firm_id, user, refusal, request_meta)
    # Raised outside the block: raising inside would roll back the count and the audit event.
    if logged_in is None:
        raise _bad_credentials()
    if portal_token:
        _end_preview(portal_token)
    _upgrade_hash(firm_id, found.id, current_hash, password)
    return logged_in


def _end_preview(portal_token: str) -> None:
    try:
        portal_sessions.end_preview(portal_token)
    except SQLAlchemyError as error:
        # The session exists: failing now would leave it without a cookie. The preview is
        # read-only and ends by itself within 2 hours.
        log.warning("auth.end_preview_failed", error_type=type(error).__name__)


def _upgrade_hash(firm_id: UUID, user_id: UUID, old_hash: str | None, password: str) -> None:
    """Rehash an outdated password after the login has committed, without holding the user row
    while argon2 runs. Only replaces the hash it read: a reset or another login in between wins.
    """
    if not old_hash or not password_needs_rehash(old_hash):
        return
    try:
        new_hash = hash_password(password)
        with tenant_session(firm_id) as db:
            db.execute(
                update(User)
                .where(User.id == user_id, User.password_hash == old_hash)
                .values(password_hash=new_hash)
            )
    except Exception as error:
        # The session exists: failing now would leave it without a cookie. The next login retries.
        log.warning("auth.rehash_failed", user_id=str(user_id), error_type=type(error).__name__)


def _open_session(db: Session, firm_id: UUID, user: User, request_meta: RequestMeta) -> LoggedIn:
    lockout.clear(user)
    user.last_login_at = datetime.now(UTC)
    token = sessions.start(db, user.id, firm_id, request_meta)
    _audit(db, firm_id, AuditAction.LOGIN_SUCCEEDED, user.id, request_meta)
    return LoggedIn(token, mfa_enrolled=user.mfa_enabled_at is not None)


def _record_refusal(
    db: Session, firm_id: UUID, user: User, refusal: str, request_meta: RequestMeta
) -> None:
    # While locked nothing is written: the lock is already on record, and the audit log
    # cannot be pruned, so repeated attempts must not be able to grow it.
    if refusal == "locked":
        return
    # No user actor: a refused attempt is not proof that the owner made it.
    record(
        db,
        firm_id,
        Actor.SYSTEM,
        AuditAction.LOGIN_FAILED,
        Entity("user", user.id),
        metadata={"reason": refusal},
        request_meta=request_meta,
    )
    if refusal == "bad_password" and user.password_hash is not None:
        lockout.count_failure(db, firm_id, user, request_meta)


def log_out(staff: StaffContext, request_meta: RequestMeta) -> None:
    with tenant_session(staff.firm_id) as db:
        sessions.revoke(db, staff.session_id)
        # "Open as client" previews end with the staff member's sign-out (security.md §3).
        portal_sessions.end_staff_previews(db, staff.firm_id, staff.user_id)
        _audit(db, staff.firm_id, AuditAction.LOGGED_OUT, staff.user_id, request_meta)


def _refusal(user: User, *, matched: bool) -> str | None:
    """Why this attempt is refused (for the audit log only), or None to let it in."""
    if lockout.locked_seconds(user):
        return "locked"
    if not matched:
        return "bad_password"
    if user.email_verified_at is None:
        return "unverified"
    return None


def _audit(
    db: Session, firm_id: UUID, action: AuditAction, user_id: UUID, request_meta: RequestMeta
) -> None:
    record(
        db, firm_id, Actor.user(user_id), action, Entity("user", user_id), request_meta=request_meta
    )


def _bad_credentials() -> UnauthenticatedError:
    return UnauthenticatedError("Incorrect email or password.")
