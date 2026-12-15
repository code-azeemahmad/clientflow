"""TOTP enrolment, verification and recovery codes (docs/security.md §2). Never imports FastAPI.

Every route here needs a session that has passed the password step. A wrong code counts toward
the same lockout as a wrong password, so switching steps buys no extra guesses, and toward caps of
its own: 5 in 15 minutes lock the account for 15 minutes; 20 in a day lock it for 24 hours and
email the user, whose password someone else may have.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from app.core.db import tenant_session
from app.core.errors import (
    ConflictError,
    FieldError,
    RateLimitedError,
    UnauthenticatedError,
    ValidationFailedError,
)
from app.core.ratelimit import enforce, identity, parse_rate
from app.core.request_context import RequestMeta
from app.core.security import (
    decrypt_field,
    encrypt_field,
    hash_recovery_code,
    new_recovery_code,
    new_totp_secret,
    qr_svg_data_uri,
    totp_provisioning_uri,
    verify_totp,
)
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.auth import lockout, sessions
from app.modules.auth.emails import AuthEmailKind, app_url
from app.modules.auth.models import MfaRecoveryCode, User
from app.modules.auth.schemas import MfaEnrollResponse
from app.modules.auth.sessions import StaffContext
from app.workers.tasks import emails as email_tasks

RECOVERY_CODE_COUNT = 10
_PER_ACCOUNT_LIMIT = parse_rate("10/15m")  # attempts, right or wrong


@dataclass(frozen=True)
class MfaPassed:
    token: str = field(repr=False)  # the rotated session token, for the cookie only
    recovery_codes: list[str] | None = field(default=None, repr=False)


def enroll(staff: StaffContext) -> MfaEnrollResponse:
    """A new pending secret. Each call replaces it, so one seen by someone else is not reused."""
    with tenant_session(staff.firm_id) as db:
        user = _locked_user(db, staff.user_id)
        if seconds := lockout.locked_seconds(user):
            raise RateLimitedError(seconds)
        if user.mfa_enabled_at is not None:
            raise ConflictError("Two-factor authentication is already set up.")
        secret = new_totp_secret()
        user.mfa_secret_enc = encrypt_field(secret)
        email = user.email
    uri = totp_provisioning_uri(secret, email)
    return MfaEnrollResponse(otpauth_uri=uri, qr_svg=qr_svg_data_uri(uri))


def verify(staff: StaffContext, code: str, request_meta: RequestMeta) -> MfaPassed:
    """Check a TOTP code. The first one enables MFA and returns the recovery codes."""

    def check(db: Session, user: User) -> bool:
        if user.mfa_secret_enc is None:
            raise ConflictError("Set up two-factor authentication first.")
        return _use_totp_code(db, user, code)

    def passed(db: Session, user: User) -> list[str] | None:
        codes = None
        if user.mfa_enabled_at is None:
            user.mfa_enabled_at = datetime.now(UTC)
            codes = _new_recovery_codes(db, user.id)
            _audit(db, staff, AuditAction.MFA_ENROLLED, request_meta)
        _audit(db, staff, AuditAction.MFA_VERIFIED, request_meta)
        return codes

    return _attempt(staff, request_meta, check, passed)


def recover(staff: StaffContext, code: str, request_meta: RequestMeta) -> MfaPassed:
    """Pass MFA with a recovery code, which is used up."""

    def check(db: Session, user: User) -> bool:
        if user.mfa_enabled_at is None:
            raise ConflictError("Set up two-factor authentication first.")
        return _use_recovery_code(db, user.id, code)

    def passed(db: Session, _user: User) -> None:
        _audit(db, staff, AuditAction.MFA_RECOVERY_CODE_USED, request_meta)

    return _attempt(staff, request_meta, check, passed)


def _attempt(
    staff: StaffContext,
    request_meta: RequestMeta,
    check: Callable[[Session, User], bool],
    passed: Callable[[Session, User], list[str] | None],
) -> MfaPassed:
    """One guess at the second factor: limited, judged under the user's row lock, counted."""
    if staff.mfa_verified:
        raise ConflictError("This session has already passed two-factor authentication.")
    enforce("auth.mfa_account", _PER_ACCOUNT_LIMIT, identity(str(staff.user_id)))
    result = None
    notify = None  # the address to warn when the daily cap locks the account
    with tenant_session(staff.firm_id) as db:
        user = _locked_user(db, staff.user_id)
        if seconds := lockout.locked_seconds(user):
            raise RateLimitedError(seconds)
        if check(db, user):
            token = sessions.rotate_after_mfa(db, staff.session_id)
            if token is None:  # revoked or verified by a parallel request
                raise UnauthenticatedError
            lockout.clear(user)
            result = MfaPassed(token, passed(db, user))
        else:
            record(
                db,
                staff.firm_id,
                Actor.SYSTEM,
                AuditAction.MFA_FAILED,
                Entity("user", user.id),
                request_meta=request_meta,
            )
            daily_cap_hit = lockout.count_mfa_failure(db, staff.firm_id, user, request_meta)
            if daily_cap_hit and not user.is_demo:  # demo accounts never get email
                notify = user.email
    # Raised outside the block: raising inside would roll back the count and the audit event.
    if notify is not None:  # a failed enqueue is logged there; the lock stands either way
        email_tasks.enqueue_auth_email(
            AuthEmailKind.MFA_FAILURES, notify, {"link": app_url("/reset")}
        )
    if result is None:
        message = "That code is not valid."
        raise ValidationFailedError([FieldError(field="code", code="incorrect", message=message)])
    return result


def _locked_user(db: Session, user_id: UUID) -> User:
    return db.execute(select(User).where(User.id == user_id).with_for_update()).scalar_one()


def _use_totp_code(db: Session, user: User, code: str) -> bool:
    """True once per time step: a code seen over someone's shoulder cannot be replayed."""
    assert user.mfa_secret_enc is not None  # noqa: S101 - checked by the caller
    step = verify_totp(decrypt_field(user.mfa_secret_enc), code)
    if step is None:
        return False
    newer = or_(User.mfa_last_totp_step.is_(None), User.mfa_last_totp_step < step)
    claimed = db.execute(
        update(User)
        .where(User.id == user.id, newer)
        .values(mfa_last_totp_step=step)
        .returning(User.id)
    ).scalar_one_or_none()
    return claimed is not None


def _use_recovery_code(db: Session, user_id: UUID, typed: str) -> bool:
    used = db.execute(
        update(MfaRecoveryCode)
        .where(
            MfaRecoveryCode.user_id == user_id,
            MfaRecoveryCode.code_hash == hash_recovery_code(typed),
            MfaRecoveryCode.used_at.is_(None),
        )
        .values(used_at=datetime.now(UTC))
        .returning(MfaRecoveryCode.id)
    ).scalar_one_or_none()
    return used is not None


def _new_recovery_codes(db: Session, user_id: UUID) -> list[str]:
    """Replace any earlier codes; only the hashes are stored."""
    db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user_id))
    codes = [new_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
    db.add_all(
        MfaRecoveryCode(user_id=user_id, code_hash=hash_recovery_code(code)) for code in codes
    )
    return codes


def _audit(
    db: Session, staff: StaffContext, action: AuditAction, request_meta: RequestMeta
) -> None:
    record(
        db,
        staff.firm_id,
        Actor.user(staff.user_id),
        action,
        Entity("user", staff.user_id),
        request_meta=request_meta,
    )
