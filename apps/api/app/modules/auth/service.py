"""Sign-up and email verification (docs/security.md §2). Never imports FastAPI.

No account enumeration: sign-up behaves the same from outside whether or not the address has
an account. The password is hashed before the lookup, so both paths cost about the same, and
an existing account is never changed: its owner gets an email instead.

Verifying needs the password as well as the link. Otherwise someone could sign up with another
person's address and have that person activate the account with a password they don't know.
"""

from datetime import UTC, datetime
from typing import cast
from uuid import UUID, uuid4

import structlog
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.db import system_session, tenant_session
from app.core.errors import FieldError, ValidationFailedError
from app.core.ratelimit import enforce, identity, parse_rate
from app.core.request_context import RequestMeta
from app.core.security import (
    hash_password,
    hash_token,
    new_token,
    password_problems,
    verify_password,
)
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.auth.emails import EMAIL_LIFETIMES, AuthEmailKind, app_url
from app.modules.auth.models import VERIFY_EMAIL, AuthToken, User
from app.modules.auth.schemas import (
    MeFirm,
    MeResponse,
    MeUsage,
    MeUser,
    SignupRequest,
)
from app.modules.auth.sessions import StaffContext
from app.modules.firms import service as firms_service
from app.modules.firms.models import PlanCode
from app.modules.requests import service as requests_service
from app.workers.tasks import emails as email_tasks

log = structlog.get_logger()

# Applies to any address, registered or not, so nobody's inbox can be flooded.
_PER_EMAIL_LIMIT = parse_rate("3/h")
# Password guesses through a verification link, per account.
_PER_ACCOUNTVERIFY_EMAIL_LIMIT = parse_rate("10/h")
_PASSWORD_MESSAGES = {
    "invalid_characters": "The password contains characters that cannot be used.",
    "too_short": "Use at least 12 characters.",
    "too_long": "Use at most 128 characters.",
    "too_common": "This password is too common. Choose another.",
    "matches_email": "The password must not resemble your email address.",
}


def sign_up(data: SignupRequest, request_meta: RequestMeta) -> None:
    """Create a firm and its unverified owner, or tell the owner of an existing account."""
    password = data.password.get_secret_value()
    # Before the limit: a refused password sends nothing, so it must not use up the quota.
    check_password(password, data.email)
    enforce("auth.signup_email", _PER_EMAIL_LIMIT, identity(data.email))
    password_hash = hash_password(password)

    firm_id = uuid4()
    with tenant_session(firm_id) as db:
        user_id = db.execute(
            insert(User)
            .values(email=data.email, full_name=data.full_name, password_hash=password_hash)
            .on_conflict_do_nothing(index_elements=[User.email])
            .returning(User.id)
        ).scalar_one_or_none()
        if user_id is not None:
            firms_service.provision_firm(
                db,
                firm_id,
                name=data.firm_name,
                country=data.country,
                timezone=data.timezone,
                owner_id=user_id,
                request_meta=request_meta,
            )
            token = _issue_verification(db, user_id, firm_id)
            record(
                db,
                firm_id,
                Actor.user(user_id),
                AuditAction.SIGNED_UP,
                Entity("user", user_id),
                request_meta=request_meta,
            )
    # Emails are queued after commit: the token row must exist when the link is opened.
    if user_id is None:
        _notify_existing(data.email)
    else:
        _send_verification(data.email, token)


def verify_email(raw_token: str, password: str, request_meta: RequestMeta) -> None:
    """Consume a verification link. Unknown, used and expired links all look the same.

    A wrong password leaves the link usable.
    """
    token_hash = hash_token(raw_token)
    live = (
        AuthToken.token_hash == token_hash,
        AuthToken.purpose == VERIFY_EMAIL,
        AuthToken.used_at.is_(None),
        AuthToken.expires_at > datetime.now(UTC),
    )
    with system_session() as db:
        found = db.execute(
            select(AuthToken.firm_id, AuthToken.user_id, User.password_hash)
            .join(User, User.id == AuthToken.user_id)
            .where(*live)
        ).one_or_none()
    if found is None or found.firm_id is None:
        raise _invalid_link()
    firm_id, owner_id = found.firm_id, found.user_id
    # Outside any transaction: argon2 is slow on purpose and must not hold a row lock.
    enforce("auth.verify_account", _PER_ACCOUNTVERIFY_EMAIL_LIMIT, identity(str(owner_id)))
    if not verify_password(found.password_hash, password):
        raise _wrong_password()

    with tenant_session(firm_id) as db:
        # One verification per user at a time: two different links used at once would
        # otherwise each lock their own token and then wait for the other's (deadlock).
        db.execute(select(User.id).where(User.id == owner_id).with_for_update())
        # Claimed atomically: of two concurrent clicks only one gets a row back.
        now = datetime.now(UTC)
        user_id = db.execute(
            update(AuthToken).where(*live).values(used_at=now).returning(AuthToken.user_id)
        ).scalar_one_or_none()
        if user_id is None:
            raise _invalid_link()
        db.execute(
            update(AuthToken)
            .where(
                AuthToken.user_id == user_id,
                AuthToken.purpose == VERIFY_EMAIL,
                AuthToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        db.execute(
            update(User)
            .where(User.id == user_id, User.email_verified_at.is_(None))
            .values(email_verified_at=now)
        )
        record(
            db,
            firm_id,
            Actor.user(user_id),
            AuditAction.EMAIL_VERIFIED,
            Entity("user", user_id),
            request_meta=request_meta,
        )


def describe_me(staff: StaffContext) -> MeResponse:
    """The signed-in user, their firm and what it has used."""
    with system_session() as db:
        user = db.execute(select(User).where(User.id == staff.user_id)).scalar_one()
    with tenant_session(staff.firm_id) as db:
        firm = firms_service.get_firm(db, staff.firm_id)
        staff_users = firms_service.count_members(db, staff.firm_id)
        active_clients = requests_service.active_client_count(db, staff.firm_id)
    return MeResponse(
        user=MeUser(id=user.id, email=user.email, full_name=user.full_name),
        firm=MeFirm(
            id=firm.id,
            name=firm.name,
            slug=firm.slug,
            country=firm.country,
            timezone=firm.timezone,
        ),
        role=staff.role,
        plan=cast("PlanCode", firm.plan_code),  # limited by a CHECK
        usage=MeUsage(
            active_clients=active_clients,
            staff_users=staff_users,
            storage_bytes=firm.storage_bytes_used,
        ),
        is_demo=firm.is_demo,
    )


def check_password(password: str, email: str, *, field: str = "password") -> None:
    """Refuse a password that breaks the rules, one `errors[]` entry per problem on `field`."""
    problems = password_problems(password, email=email)
    if problems:
        raise ValidationFailedError(
            [
                FieldError(field=field, code=code, message=_PASSWORD_MESSAGES[code])
                for code in problems
            ]
        )


def _invalid_link() -> ValidationFailedError:
    message = "This link is invalid or has expired."
    return ValidationFailedError(
        [FieldError(field="token", code="invalid_or_expired", message=message)]
    )


def _wrong_password() -> ValidationFailedError:
    # Only someone holding a live link gets this far, so it reveals nothing about other accounts.
    message = "That is not the password for this account."
    return ValidationFailedError([FieldError(field="password", code="incorrect", message=message)])


def _issue_verification(db: Session, user_id: UUID, firm_id: UUID) -> str:
    """Store a new token's hash and return the raw token, which exists only in the email."""
    raw, token_hash = new_token()
    db.add(
        AuthToken(
            purpose=VERIFY_EMAIL,
            user_id=user_id,
            firm_id=firm_id,
            token_hash=token_hash,
            expires_at=datetime.now(UTC) + EMAIL_LIFETIMES[AuthEmailKind.VERIFY_EMAIL],
        )
    )
    return raw


def _send_verification(to: str, token: str) -> None:
    # A failed enqueue is logged there; signing up again sends a new link.
    email_tasks.enqueue_auth_email(
        AuthEmailKind.VERIFY_EMAIL, to, {"link": app_url(f"/verify-email?token={token}")}
    )


def _notify_existing(email: str) -> None:
    """A new link if the account is still unverified, otherwise a "sign in instead" note.

    Sent to the stored address. Demo accounts never get email.
    """
    with system_session() as db:
        user = db.execute(
            select(User.id, User.email, User.is_demo, User.email_verified_at).where(
                User.email == email
            )
        ).one_or_none()
        if user is None or user.is_demo:
            return
        firm_id = None
        if user.email_verified_at is None:
            firm_id = firms_service.first_firm_of(db, user.id)
    log.info("signup_for_existing_account", user_id=str(user.id))
    if firm_id is None:
        email_tasks.enqueue_auth_email(
            AuthEmailKind.ACCOUNT_EXISTS, user.email, {"link": app_url("/login")}
        )
        return
    with tenant_session(firm_id) as db:
        token = _issue_verification(db, user.id, firm_id)
    _send_verification(user.email, token)
