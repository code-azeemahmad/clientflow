"""Firms and their members. Never imports FastAPI."""

import re
import secrets
import unicodedata
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.plans import TRIAL_LENGTH, TRIAL_PLAN
from app.core.request_context import RequestMeta
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.firms.models import Firm, Membership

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
    """Create a trial firm owned by `owner_id`, in `tenant_session(firm_id)`.

    TODO(T3.2): copy the system checklist templates into the new firm.
    """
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
    record(
        db,
        firm_id,
        Actor.user(owner_id),
        AuditAction.FIRM_CREATED,
        Entity("firm", firm_id),
        request_meta=request_meta,
    )
