"""Tenant root: firms and their members (docs/database.md §3.2).

RLS: `firms` is visible only as the current firm (policy on `id`), `memberships` by
`firm_id`. Login lists a user's firms through `memberships_for_user()` (definer function).
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal, get_args
from uuid import UUID

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, check_in

PlanCode = Literal["trial", "solo", "practice", "firm", "demo"]
MemberRole = Literal["owner", "staff"]
PLAN_CODES = get_args(PlanCode)
MEMBER_ROLES = get_args(MemberRole)


class Firm(Base):
    __tablename__ = "firms"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 120", name="name_length"),
        CheckConstraint(
            "slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$' AND length(slug) <= 63", name="slug_format"
        ),
        CheckConstraint(
            "ai_confidence_threshold BETWEEN 0.50 AND 0.99", name="ai_confidence_threshold_range"
        ),
        CheckConstraint("retention_months BETWEEN 3 AND 24", name="retention_months_range"),
        CheckConstraint("storage_bytes_used >= 0", name="storage_bytes_used_non_negative"),
        CheckConstraint(check_in("plan_code", PLAN_CODES), name="plan_code"),
        CheckConstraint("NOT is_demo OR demo_expires_at IS NOT NULL", name="demo_expiry"),
        Index("ix_firms_demo_expires_at", "demo_expires_at", postgresql_where=text("is_demo")),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    name: Mapped[str]
    slug: Mapped[str] = mapped_column(unique=True)
    country: Mapped[str] = mapped_column(CHAR(2), server_default="GB")
    timezone: Mapped[str] = mapped_column(server_default="Europe/London")
    ai_enabled: Mapped[bool] = mapped_column(server_default=true())
    ai_auto_accept: Mapped[bool] = mapped_column(server_default=false())
    ai_confidence_threshold: Mapped[Decimal] = mapped_column(
        Numeric(3, 2), server_default=text("0.90")
    )
    retention_months: Mapped[int] = mapped_column(SmallInteger, server_default=text("12"))
    reminder_defaults: Mapped[dict[str, object]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    storage_bytes_used: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    plan_code: Mapped[str] = mapped_column(server_default="trial")
    trial_ends_at: Mapped[datetime | None]
    is_demo: Mapped[bool] = mapped_column(server_default=false())
    demo_expires_at: Mapped[datetime | None]
    demo_uploads_used: Mapped[int] = mapped_column(SmallInteger, server_default=text("0"))
    demo_ai_used: Mapped[int] = mapped_column(SmallInteger, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    deleted_at: Mapped[datetime | None]


class Membership(Base):
    """A user's role in a firm. "At least one owner" is enforced in the service layer."""

    __tablename__ = "memberships"
    __table_args__ = (
        CheckConstraint(check_in("role", MEMBER_ROLES), name="role"),
        UniqueConstraint("firm_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    # memberships_for_user() looks rows up by user
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
