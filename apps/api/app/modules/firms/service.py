"""Firms and their members. Never imports FastAPI."""

import re
import secrets
import unicodedata
from datetime import UTC, date, datetime
from typing import cast
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError
from app.core.plans import TRIAL_LENGTH, TRIAL_PLAN
from app.core.request_context import RequestMeta
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.firms.models import Firm, MemberRole, Membership
from app.modules.templates import service as templates_service

_SLUG_STEM_LENGTH = 50  # leaves room for "-<8 hex>" within the 63-character CHECK
_NOT_SLUG = re.compile(r"[^a-z0-9]+")


def make_slug(name: str) -> str:
    """`"Smith & Co"` -> `smith-co-1f3a9c0d`.

    The random suffix avoids collisions without looking at other firms (RLS hides them), so
    a slug never reveals which firm names are taken.
    """
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    stem = _NOT_SLUG.sub("-", ascii_name.lower())[:_SLUG_STEM_LENGTH].strip("-")
    return f"{stem or 'firm'}-{secrets.token_hex(4)}"


def provision_firm(  # noqa: PLR0913 - the firm's sign-up fields
    db: Session,
    firm_id: UUID,
    *,
    name: str,
    country: str,
    timezone: str,
    owner_id: UUID,
    request_meta: RequestMeta,
) -> None:
    """Create a trial firm owned by `owner_id`, with its own copy of the system checklist
    templates, in `tenant_session(firm_id)`."""
    db.add(
        Firm(
            id=firm_id,
            name=name,
            slug=make_slug(name),
            country=country,
            timezone=timezone,
            plan_code=TRIAL_PLAN,
            trial_ends_at=datetime.now(UTC) + TRIAL_LENGTH,
        )
    )
    db.flush()  # no ORM relationship orders the membership insert after the firm
    db.add(Membership(firm_id=firm_id, user_id=owner_id, role="owner"))
    templates_service.copy_system_templates(db, firm_id)
    record(
        db,
        firm_id,
        Actor.user(owner_id),
        AuditAction.FIRM_CREATED,
        Entity("firm", firm_id),
        request_meta=request_meta,
    )


def first_firm_of(db: Session, user_id: UUID) -> UUID | None:
    """The firm a user signs in to: their oldest live membership (works before any tenant)."""
    firm_id: UUID | None = db.execute(
        text("SELECT firm_id FROM memberships_for_user(:user_id) LIMIT 1"), {"user_id": user_id}
    ).scalar_one_or_none()
    return firm_id


def member_role(db: Session, firm_id: UUID, user_id: UUID) -> MemberRole | None:
    role = db.execute(
        select(Membership.role).where(Membership.firm_id == firm_id, Membership.user_id == user_id)
    ).scalar_one_or_none()
    return cast("MemberRole | None", role)  # the column's CHECK allows no other value


def get_firm(db: Session, firm_id: UUID) -> Firm:
    return db.execute(select(Firm).where(Firm.id == firm_id)).scalar_one()


def firm_today(db: Session, firm_id: UUID) -> date:
    """Today's date where the firm is (due dates and "overdue" use the firm's time zone)."""
    timezone = db.execute(select(Firm.timezone).where(Firm.id == firm_id)).scalar_one()
    return datetime.now(ZoneInfo(timezone)).date()


def count_members(db: Session, firm_id: UUID) -> int:
    return db.execute(
        select(func.count()).select_from(Membership).where(Membership.firm_id == firm_id)
    ).scalar_one()


def confirm_owner(db: Session, firm_id: UUID, user_id: UUID) -> None:
    """Re-check, inside the caller's transaction, that `user_id` is still an owner, holding a
    share lock on their membership until commit. The session check ran in an earlier
    transaction: an owner removed meanwhile must not finish an owner-only action."""
    role = db.execute(
        select(Membership.role)
        .where(Membership.firm_id == firm_id, Membership.user_id == user_id)
        .with_for_update(read=True)
    ).scalar_one_or_none()
    if role != "owner":
        raise ForbiddenError
