"""Log in and out (docs/security.md §2). Never imports FastAPI.

Every refusal is the same 401: unknown address, wrong password, unverified or locked account.
Otherwise login would tell which addresses have accounts, or that a password guess was right.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import system_session, tenant_session
from app.core.errors import RateLimitedError, UnauthenticatedError
from app.core.ratelimit import enforce, identity, parse_rate
from app.core.request_context import RequestMeta
from app.core.security import hash_password, password_needs_rehash, verify_password
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.auth import sessions
from app.modules.auth.models import User
from app.modules.auth.schemas import LoginRequest
from app.modules.auth.sessions import StaffContext
from app.modules.firms import service as firms_service

_PER_CLIENT_AND_EMAIL_LIMIT = parse_rate("10/15m")
# Nine failures fit in the window; the tenth is refused by it, and that locks the account.
_FAILURE_WINDOW = parse_rate("9/15m")
LOCK_DURATION = timedelta(minutes=15)


@dataclass(frozen=True)
class LoggedIn:
    token: str = field(repr=False)  # raw, for the cookie only
    mfa_enrolled: bool


def log_in(
    data: LoginRequest, request_meta: RequestMeta, *, client: str, previous_token: str | None = None
) -> LoggedIn:
    """Check the password and open a session that still has to pass MFA.

    `previous_token` is the session cookie the browser already held; a successful login ends it.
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

    logged_in = None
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
            logged_in = _open_session(db, firm_id, user, password, request_meta)
        else:
            _record_refusal(db, firm_id, user, refusal, request_meta)
    # Raised outside the block: raising inside would roll back the count and the audit event.
    if logged_in is None:
        raise _bad_credentials()
    return logged_in


def _open_session(
    db: Session, firm_id: UUID, user: User, password: str, request_meta: RequestMeta
) -> LoggedIn:
    # Upgraded only once the login is accepted, so a refused one never does extra work.
    if user.password_hash and password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.failed_login_count = 0
    user.locked_until = None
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
        _count_failure(db, firm_id, user, request_meta)


def log_out(staff: StaffContext, request_meta: RequestMeta) -> None:
    with tenant_session(staff.firm_id) as db:
        sessions.revoke(db, staff.session_id)
        _audit(db, staff.firm_id, AuditAction.LOGGED_OUT, staff.user_id, request_meta)


def _refusal(user: User, *, matched: bool) -> str | None:
    """Why this attempt is refused (for the audit log only), or None to let it in."""
    if user.locked_until is not None and user.locked_until > datetime.now(UTC):
        return "locked"
    if not matched:
        return "bad_password"
    if user.email_verified_at is None:
        return "unverified"
    return None


def _count_failure(db: Session, firm_id: UUID, user: User, request_meta: RequestMeta) -> None:
    user.failed_login_count += 1
    try:
        enforce("auth.login_failure", _FAILURE_WINDOW, identity(str(user.id)))
    except RateLimitedError:
        user.locked_until = datetime.now(UTC) + LOCK_DURATION
        _audit(db, firm_id, AuditAction.ACCOUNT_LOCKED, user.id, request_meta)


def _audit(
    db: Session, firm_id: UUID, action: AuditAction, user_id: UUID, request_meta: RequestMeta
) -> None:
    # Locking is the system's doing; the rest are things the user did.
    actor = Actor.SYSTEM if action == AuditAction.ACCOUNT_LOCKED else Actor.user(user_id)
    record(db, firm_id, actor, action, Entity("user", user_id), request_meta=request_meta)


def _bad_credentials() -> UnauthenticatedError:
    return UnauthenticatedError("Incorrect email or password.")
