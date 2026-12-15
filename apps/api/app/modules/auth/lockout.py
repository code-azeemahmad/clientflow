"""Account lockout, shared by the password and MFA steps so guesses count together
(docs/security.md §2). Callers hold the user's row lock. Never imports FastAPI.

Wrong second-factor codes also have caps of their own, because whoever reaches that step
already has the password: a short one per 15 minutes and a daily one that tells the user.
"""

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from math import ceil
from uuid import UUID

import redis
import structlog
from sqlalchemy.orm import Session

from app.core.errors import RateLimitedError
from app.core.ratelimit import Rate, bucket_key, enforce, identity, parse_rate
from app.core.request_context import RequestMeta
from app.core.valkey import ValkeyNotConfiguredError, get_valkey
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.auth.models import User

log = structlog.get_logger()

# Each window lets one failure fewer than its cap through; the refused one locks the account.
# A refused failure is not recorded, so by the time a lock ends its window has drained.
_FAILURE_WINDOW = parse_rate("9/15m")  # wrong passwords and codes together: 10th locks
_MFA_FAILURE_WINDOW = parse_rate("4/15m")  # wrong codes: 5th locks
_MFA_DAILY_WINDOW = parse_rate("19/1d")  # wrong codes: 20th locks for a day and emails
# A reset lifts the lock and empties the windows once a day: someone who holds the mailbox
# could otherwise reset after every few wrong codes and guess without limit.
_UNLOCK_BY_RESET = parse_rate("1/1d")
LOCK_DURATION = timedelta(minutes=15)
MFA_DAILY_LOCK_DURATION = timedelta(hours=24)


class LockReason(StrEnum):
    FAILURES = "failures"  # passwords and codes together
    MFA_WINDOW = "mfa_window"
    MFA_DAILY = "mfa_daily"


def locked_seconds(user: User) -> int:
    """How much longer the account is locked; 0 if it is not."""
    if user.locked_until is None:
        return 0
    return max(0, ceil((user.locked_until - datetime.now(UTC)).total_seconds()))


def count_failure(
    db: Session,
    firm_id: UUID,
    user: User,
    request_meta: RequestMeta,
    *,
    now: datetime | None = None,
) -> None:
    """A wrong password or code. `now` lets one failure that trips several windows compare
    their locks from the same instant."""
    now = now or datetime.now(UTC)
    user.failed_login_count += 1
    if _refused("auth.login_failure", _FAILURE_WINDOW, user):
        _lock(
            db,
            firm_id,
            user,
            duration=LOCK_DURATION,
            reason=LockReason.FAILURES,
            request_meta=request_meta,
            now=now,
        )


def count_mfa_failure(db: Session, firm_id: UUID, user: User, request_meta: RequestMeta) -> bool:
    """A wrong TOTP or recovery code. Returns True when the daily cap locked the account, which
    means the caller must email the user once its transaction has committed."""
    now = datetime.now(UTC)
    count_failure(db, firm_id, user, request_meta, now=now)
    # The wider window first, so a failure refused by it does not also fill the narrower one.
    if _refused("auth.mfa_failure_daily", _MFA_DAILY_WINDOW, user):
        _lock(
            db,
            firm_id,
            user,
            duration=MFA_DAILY_LOCK_DURATION,
            reason=LockReason.MFA_DAILY,
            request_meta=request_meta,
            now=now,
        )
        return True
    if _refused("auth.mfa_failure", _MFA_FAILURE_WINDOW, user):
        _lock(
            db,
            firm_id,
            user,
            duration=LOCK_DURATION,
            reason=LockReason.MFA_WINDOW,
            request_meta=request_meta,
            now=now,
        )
    return False


_FAILURE_SCOPES = ("auth.login_failure", "auth.mfa_failure", "auth.mfa_failure_daily")


def clear(user: User) -> None:
    user.failed_login_count = 0
    user.locked_until = None


def may_lift_by_reset(user_id: UUID) -> bool:
    """True for the first password reset of the account in 24 hours, which may lift the lock
    (`clear`, then `reset_windows` after commit). Later ones leave the lock and windows."""
    try:
        enforce("auth.reset_unlock", _UNLOCK_BY_RESET, identity(str(user_id)))
    except RateLimitedError:
        return False
    return True


def reset_windows(user_id: UUID) -> None:
    """Forget the failures counted so far. For password reset (T2.6), after its commit and
    with `clear`: otherwise the next typo after a reset would lock the account again. A
    successful sign-in keeps them, since whoever guessed may still have the password."""
    who = identity(str(user_id))
    try:
        get_valkey().delete(*(bucket_key(scope, who) for scope in _FAILURE_SCOPES))
    except (redis.RedisError, ValkeyNotConfiguredError) as exc:
        # The reset has committed and the account is unlocked; at worst the old failures age
        # out within a day. The error text can quote the Valkey URL: log the type only.
        log.error("lockout_windows_reset_failed", error=type(exc).__name__)


def _refused(scope: str, rate: Rate, user: User) -> bool:
    try:
        enforce(scope, rate, identity(str(user.id)))
    except RateLimitedError:
        return True
    return False


def _lock(  # noqa: PLR0913 - the audit event needs all of them
    db: Session,
    firm_id: UUID,
    user: User,
    *,
    duration: timedelta,
    reason: LockReason,
    request_meta: RequestMeta,
    now: datetime,
) -> None:
    """Lock until `duration` from now, never shortening a longer lock already set. Audited
    only when the lock gets longer, so one failure that trips two windows is not logged twice
    for nothing."""
    until = now + duration
    if user.locked_until is not None and user.locked_until >= until:
        return
    user.locked_until = until
    record(
        db,
        firm_id,
        Actor.SYSTEM,
        AuditAction.ACCOUNT_LOCKED,
        Entity("user", user.id),
        metadata={"reason": reason.value},
        request_meta=request_meta,
    )
