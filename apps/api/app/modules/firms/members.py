"""Members and invitations (FR-FIRM-02, docs/security.md §2). Never imports FastAPI.

Seats: members plus live invitations count toward the plan's staff limit, checked under the
firm's row lock so two invitations sent at once cannot both take the last seat. An address
that already has an account is invited like any other, so the owner learns nothing, but the
invitation is refused at accept: one firm per account for now (D-30). That includes someone
removed from their only firm: their account stays, so they cannot be invited back yet.

`accept_invite` is served by the auth router (`/auth/invites/accept`, a public route), but the
rules live here with the rest of the membership code.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import ColumnElement, delete, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.db import system_session, tenant_session
from app.core.errors import (
    ConflictError,
    FieldError,
    ForbiddenError,
    NotFoundError,
    PlanLimitExceededError,
    ValidationFailedError,
)
from app.core.plans import STAFF_USER_LIMITS
from app.core.ratelimit import enforce, identity, parse_rate
from app.core.request_context import RequestMeta
from app.core.security import hash_password, hash_token, new_token
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.auth import service as auth_service
from app.modules.auth import sessions
from app.modules.auth.emails import EMAIL_LIFETIMES, AuthEmailKind, app_url
from app.modules.auth.models import INVITE, AuthToken, User
from app.modules.auth.sessions import StaffContext
from app.modules.firms.models import Firm, Membership
from app.modules.firms.schemas import InviteRequest, InviteResponse, Member, MemberList
from app.modules.firms.service import confirm_owner, member_role
from app.workers.tasks import emails as email_tasks

# Invitation emails carry names the owner typed, from our domain: keep the volume small.
_INVITES_PER_FIRM = parse_rate("20/1d")


def list_members(staff: StaffContext) -> MemberList:
    with tenant_session(staff.firm_id) as db:
        rows = db.execute(
            select(Membership.user_id, User.full_name, User.email, Membership.role)
            .join(User, User.id == Membership.user_id)
            .where(Membership.firm_id == staff.firm_id)
            .order_by(Membership.created_at, Membership.user_id)
        ).all()
    return MemberList(
        items=[
            Member(user_id=row.user_id, full_name=row.full_name, email=row.email, role=row.role)
            for row in rows
        ]
    )


def remove_member(staff: StaffContext, user_id: UUID, request_meta: RequestMeta) -> None:
    """Owner only. Ends the user's sessions in this firm with it.

    Lock order users -> memberships -> sessions (docs/database.md §4). The target's row and
    every owner row are locked in id order, so two owners removing each other at once cannot
    leave the firm without one, and an owner removed meanwhile cannot finish a removal.
    """
    _require_owner(staff)
    with tenant_session(staff.firm_id) as db:
        # Unlocked first: nobody can hold a lock on another firm's user by guessing ids.
        if member_role(db, staff.firm_id, user_id) is None:
            raise NotFoundError
        email = db.execute(
            select(User.email).where(User.id == user_id).with_for_update()
        ).scalar_one()
        rows = db.execute(
            select(Membership.user_id, Membership.role)
            .where(
                Membership.firm_id == staff.firm_id,
                or_(Membership.role == "owner", Membership.user_id == user_id),
            )
            .order_by(Membership.user_id)
            .with_for_update()
        ).all()
        roles = {member: kind for member, kind in rows}
        if roles.get(staff.user_id) != "owner":
            raise ForbiddenError
        role = roles.get(user_id)
        if role is None:  # removed by someone else meanwhile
            raise NotFoundError
        if [member for member, kind in roles.items() if kind == "owner"] == [user_id]:
            raise ConflictError("A firm needs at least one owner.")
        db.execute(
            delete(Membership).where(
                Membership.firm_id == staff.firm_id, Membership.user_id == user_id
            )
        )
        sessions.revoke_for_user_in_firm(db, user_id, staff.firm_id)
        record(
            db,
            staff.firm_id,
            Actor.user(staff.user_id),
            AuditAction.MEMBER_REMOVED,
            Entity("user", user_id),
            metadata={"email": email, "role": role},
            request_meta=request_meta,
        )


def invite(staff: StaffContext, data: InviteRequest, request_meta: RequestMeta) -> InviteResponse:
    """Owner only. Replaces a live invitation to the same address."""
    _require_owner(staff)
    enforce("firm.invites", _INVITES_PER_FIRM, identity(str(staff.firm_id)))
    with tenant_session(staff.firm_id) as db:
        firm = _locked_firm(db, staff.firm_id)
        if firm is None:  # the session's own firm, visible under RLS
            raise NotFoundError
        confirm_owner(db, staff.firm_id, staff.user_id)  # lock order firms -> memberships
        if firm.is_demo:
            raise ForbiddenError("Demo firms cannot invite members.")
        if _is_member(db, staff.firm_id, data.email):
            raise ConflictError("This person is already a member of the firm.")
        now = datetime.now(UTC)
        db.execute(
            update(AuthToken)
            .where(*_live_invites(staff.firm_id, now), AuthToken.email == data.email)
            .values(used_at=now)
        )
        _check_seats(db, firm, adding=1)
        raw, token_hash = new_token()
        expires_at = now + EMAIL_LIFETIMES[AuthEmailKind.MEMBER_INVITE]
        db.add(
            AuthToken(
                purpose=INVITE,
                firm_id=staff.firm_id,
                email=data.email,
                role=data.role,
                token_hash=token_hash,
                expires_at=expires_at,
            )
        )
        inviter = db.execute(select(User.full_name).where(User.id == staff.user_id)).scalar_one()
        record(
            db,
            staff.firm_id,
            Actor.user(staff.user_id),
            AuditAction.MEMBER_INVITED,
            Entity("firm", staff.firm_id),
            metadata={"email": data.email, "role": data.role},
            request_meta=request_meta,
        )
        firm_name = firm.name
    # After commit: the token row must exist when the link is opened. A failed enqueue is
    # logged there; inviting again sends a new link.
    email_tasks.enqueue_auth_email(
        AuthEmailKind.MEMBER_INVITE,
        data.email,
        {"link": app_url(f"/invite/{raw}"), "firm_name": firm_name, "inviter_name": inviter},
    )
    return InviteResponse(email=data.email, role=data.role, expires_at=expires_at)


def accept_invite(raw_token: str, full_name: str, password: str, request_meta: RequestMeta) -> None:
    """Create the invited user, already verified (the link proves the mailbox), and their
    membership. Does not sign them in: they log in and set up MFA like anyone else."""
    token_hash = hash_token(raw_token)
    with system_session() as db:
        found = db.execute(
            select(AuthToken.firm_id, AuthToken.email, AuthToken.role).where(
                *_live_link(token_hash)
            )
        ).one_or_none()
        has_account = (
            found is not None
            and db.execute(select(exists().where(User.email == found.email))).scalar_one()
        )
    if found is None or found.firm_id is None or found.email is None or found.role is None:
        raise _invalid_link()
    if has_account:  # only the mailbox holder gets this far
        raise ConflictError(
            "This address already has a ClientFlow account. "
            "Joining a second firm is not possible yet."
        )
    auth_service.check_password(password, found.email)
    # Outside any transaction: argon2 is slow on purpose and must not hold a row lock.
    password_hash = hash_password(password)

    with tenant_session(found.firm_id) as db:
        firm = _locked_firm(db, found.firm_id)
        claimed = db.execute(
            update(AuthToken)
            .where(*_live_link(token_hash))
            .values(used_at=datetime.now(UTC))
            .returning(AuthToken.id)
        ).scalar_one_or_none()
        if firm is None or firm.deleted_at is not None or firm.is_demo or claimed is None:
            raise _invalid_link()
        _check_seats(db, firm, adding=1, counting_invites=False)
        user_id = _create_user(db, found.email, full_name, password_hash)
        db.add(Membership(firm_id=found.firm_id, user_id=user_id, role=found.role))
        record(
            db,
            found.firm_id,
            Actor.user(user_id),
            AuditAction.MEMBER_JOINED,
            Entity("user", user_id),
            metadata={"role": found.role},
            request_meta=request_meta,
        )


def _require_owner(staff: StaffContext) -> None:
    """The route checks it too: a service is the layer that holds the rules."""
    if staff.role != "owner":
        raise ForbiddenError


def _create_user(db: Session, email: str, full_name: str, password_hash: str) -> UUID:
    user_id = db.execute(
        insert(User)
        .values(
            email=email,
            full_name=full_name,
            password_hash=password_hash,
            email_verified_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing(index_elements=[User.email])
        .returning(User.id)
    ).scalar_one_or_none()
    if user_id is None:  # signed up with this address a moment ago
        raise ConflictError("This address already has a ClientFlow account.")
    return user_id


def _check_seats(db: Session, firm: Firm, *, adding: int, counting_invites: bool = True) -> None:
    """Refuse when the firm's members (and live invitations) plus `adding` exceed its plan."""
    limit = STAFF_USER_LIMITS[firm.plan_code]  # a plan without an entry fails loudly
    if limit is None:
        return
    used = db.execute(
        select(func.count()).select_from(Membership).where(Membership.firm_id == firm.id)
    ).scalar_one()
    if counting_invites:
        used += db.execute(
            select(func.count())
            .select_from(AuthToken)
            .where(*_live_invites(firm.id, datetime.now(UTC)))
        ).scalar_one()
    if used + adding > limit:
        raise PlanLimitExceededError(limit, "Your plan has no free seats. Upgrade to add members.")


def _locked_firm(db: Session, firm_id: UUID) -> Firm | None:
    """FOR NO KEY UPDATE: serialises invite, accept and settings without blocking the inserts
    that reference the firm (audit events, tokens) elsewhere in the tenant."""
    return db.execute(
        select(Firm).where(Firm.id == firm_id).with_for_update(key_share=True)
    ).scalar_one_or_none()


def _is_member(db: Session, firm_id: UUID, email: str) -> bool:
    return db.execute(
        select(
            exists()
            .where(Membership.firm_id == firm_id, Membership.user_id == User.id)
            .where(User.email == email)
        )
    ).scalar_one()


def _live_invites(firm_id: UUID, now: datetime) -> tuple[ColumnElement[bool], ...]:
    return (
        AuthToken.firm_id == firm_id,
        AuthToken.purpose == INVITE,
        AuthToken.used_at.is_(None),
        AuthToken.expires_at > now,
    )


def _live_link(token_hash: bytes) -> tuple[ColumnElement[bool], ...]:
    return (
        AuthToken.token_hash == token_hash,
        AuthToken.purpose == INVITE,
        AuthToken.used_at.is_(None),
        AuthToken.expires_at > datetime.now(UTC),
    )


def _invalid_link() -> ValidationFailedError:
    message = "This invitation is invalid or has expired."
    return ValidationFailedError(
        [FieldError(field="token", code="invalid_or_expired", message=message)]
    )
