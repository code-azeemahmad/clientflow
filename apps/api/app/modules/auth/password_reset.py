"""Forgot and reset password (docs/security.md §2). Never imports FastAPI.

Asking for a link answers the same whether or not the address has an account. Using one sets
the new password, marks the email verified (the link proves the mailbox), and ends every session
and outstanding emailed link of the user. The first reset in a day also lifts any lockout. Two-
factor authentication stays: the mailbox alone must not get past it.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import ColumnElement, select, update
from sqlalchemy.orm import Session

from app.core.db import system_session, tenant_session
from app.core.errors import FieldError, ValidationFailedError
from app.core.ratelimit import enforce, identity, parse_rate
from app.core.request_context import RequestMeta
from app.core.security import hash_password, hash_token, new_token
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.auth import lockout, service, sessions
from app.modules.auth.emails import EMAIL_LIFETIMES, AuthEmailKind, app_url
from app.modules.auth.models import RESET_PASSWORD, VERIFY_EMAIL, AuthToken, User
from app.modules.firms import service as firms_service
from app.modules.portal import sessions as portal_sessions
from app.workers.tasks import emails as email_tasks

# Any address, registered or not, so nobody's inbox can be flooded.
_PER_EMAIL_LIMIT = parse_rate("3/h")


def request_reset(email: str, request_meta: RequestMeta) -> None:
    """Email a reset link if the address has an account that can have a password."""
    enforce("auth.reset_email", _PER_EMAIL_LIMIT, identity(email))
    with system_session() as db:
        found = db.execute(
            select(User.id, User.email, User.is_demo).where(User.email == email)
        ).one_or_none()
        firm_id = None
        if found is not None and not found.is_demo:
            firm_id = firms_service.first_firm_of(db, found.id)
    if found is None or firm_id is None:  # no account, a demo one, or one in no firm
        return
    with tenant_session(firm_id) as db:
        token = _issue(db, found.id, firm_id)
        record(
            db,
            firm_id,
            Actor.SYSTEM,  # whoever asked has proved nothing yet
            AuditAction.PASSWORD_RESET_REQUESTED,
            Entity("user", found.id),
            request_meta=request_meta,
        )
    # After commit: the token row must exist when the link is opened. A failed enqueue is
    # logged there, and asking again sends a new link.
    email_tasks.enqueue_auth_email(
        AuthEmailKind.RESET_PASSWORD, found.email, {"link": app_url(f"/reset?token={token}")}
    )


def reset_password(raw_token: str, new_password: str, request_meta: RequestMeta) -> None:
    """Use a reset link. Unknown, used and expired links all look the same."""
    token_hash = hash_token(raw_token)
    with system_session() as db:
        found = db.execute(
            select(AuthToken.user_id, User.email)
            .join(User, User.id == AuthToken.user_id)
            .where(*_live(token_hash), User.is_demo.is_(False))
        ).one_or_none()
        # The firm they belong to now, not when the link was sent: they may have left it.
        firm_id = None if found is None else firms_service.first_firm_of(db, found.user_id)
    if found is None or firm_id is None:
        raise _invalid_link()
    service.check_password(new_password, found.email, field="new_password")
    # Outside any transaction: argon2 is slow on purpose and must not hold a row lock.
    password_hash = hash_password(new_password)

    with tenant_session(firm_id) as db:
        # Serialises with login, MFA and a second link used at the same moment.
        user = db.execute(
            select(User).where(User.id == found.user_id).with_for_update()
        ).scalar_one()
        # Expiry judged now, after the slow hash, not when the request arrived.
        claimed = db.execute(
            update(AuthToken)
            .where(*_live(token_hash))
            .values(used_at=datetime.now(UTC))
            .returning(AuthToken.id)
        ).scalar_one_or_none()
        if claimed is None:  # used by a parallel request, or expired meanwhile
            raise _invalid_link()
        # Only spends the day's allowance when there is something to lift.
        needs_lift = user.failed_login_count > 0 or lockout.locked_seconds(user) > 0
        lift = needs_lift and lockout.may_lift_by_reset(user.id)
        _apply(db, user, password_hash, lift_lock=lift)
        portal_sessions.end_staff_previews(db, firm_id, user.id)
        record(
            db,
            firm_id,
            Actor.user(user.id),
            AuditAction.PASSWORD_RESET,
            Entity("user", user.id),
            metadata={"lock_lifted": lift},
            request_meta=request_meta,
        )
    if lift:  # after commit; logs and returns if Valkey is down
        lockout.reset_windows(user.id)


def _apply(db: Session, user: User, password_hash: str, *, lift_lock: bool) -> None:
    now = datetime.now(UTC)
    user.password_hash = password_hash
    if user.email_verified_at is None:
        user.email_verified_at = now
    if lift_lock:
        lockout.clear(user)
    db.execute(
        update(AuthToken)
        .where(
            AuthToken.user_id == user.id,
            AuthToken.purpose.in_((RESET_PASSWORD, VERIFY_EMAIL)),
            AuthToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    sessions.revoke_all_for_user(db, user.id)


def _issue(db: Session, user_id: UUID, firm_id: UUID) -> str:
    """Store a new token's hash and return the raw token, which exists only in the email."""
    raw, token_hash = new_token()
    db.add(
        AuthToken(
            purpose=RESET_PASSWORD,
            user_id=user_id,
            firm_id=firm_id,
            token_hash=token_hash,
            expires_at=datetime.now(UTC) + EMAIL_LIFETIMES[AuthEmailKind.RESET_PASSWORD],
        )
    )
    return raw


def _live(token_hash: bytes) -> tuple[ColumnElement[bool], ...]:
    return (
        AuthToken.token_hash == token_hash,
        AuthToken.purpose == RESET_PASSWORD,
        AuthToken.used_at.is_(None),
        AuthToken.expires_at > datetime.now(UTC),
    )


def _invalid_link() -> ValidationFailedError:
    message = "This link is invalid or has expired."
    return ValidationFailedError(
        [FieldError(field="token", code="invalid_or_expired", message=message)]
    )
