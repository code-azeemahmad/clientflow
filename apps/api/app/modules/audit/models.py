"""Append-only audit trail (docs/database.md §3.3). RLS by firm; the app role may only
SELECT and INSERT (UPDATE/DELETE revoked in migration 0001)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Identity, Index, func, text
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, check_in

ACTOR_KINDS = ("user", "client", "system")


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint(check_in("actor_kind", ACTOR_KINDS), name="actor_kind"),
        CheckConstraint("length(user_agent) <= 512", name="user_agent_length"),
        Index("ix_audit_events_firm_id_created_at", "firm_id", text("created_at DESC")),
        Index(
            "ix_audit_events_firm_id_entity_type_entity_id", "firm_id", "entity_type", "entity_id"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    actor_kind: Mapped[str]
    actor_id: Mapped[UUID | None]  # user or client id; no FK (clients come later, may be deleted)
    action: Mapped[str]  # e.g. auth.login, document.downloaded, item.rejected
    entity_type: Mapped[str]
    entity_id: Mapped[UUID | None]
    ip: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None]
    # `metadata` is reserved on declarative classes
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
