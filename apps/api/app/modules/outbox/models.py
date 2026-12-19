"""The email outbox (docs/database.md §3.3). RLS by firm.

Rows hold what an email says, never a portal token: the link is rebuilt from the row's id when
the email is sent. Auth emails carry other tokens and do not use this table.
"""

from datetime import datetime
from typing import Any, Literal, get_args
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, func, text
from sqlalchemy.dialects.postgresql import CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, check_in

EmailKind = Literal[
    "request_initial", "reminder", "item_rejected", "request_complete", "member_invite", "digest"
]
EmailStatus = Literal[
    "queued", "sent", "delivered", "bounced", "complained", "failed", "suppressed"
]
# Why an email was not sent. A provider's own error text stays in the row and the logs.
NotSentReason = Literal[
    "daily_email_limit",
    "email_limits_unavailable",
    "link_no_longer_works",
    "expired",
    "nothing_to_replace",
    "nothing_to_remind",
    "refused",
]
EMAIL_KINDS: tuple[str, ...] = get_args(EmailKind)
EMAIL_STATUSES: tuple[str, ...] = get_args(EmailStatus)


class OutboxMessage(Base):
    __tablename__ = "email_messages"
    __table_args__ = (
        CheckConstraint(check_in("kind", EMAIL_KINDS), name="kind"),
        CheckConstraint(check_in("status", EMAIL_STATUSES), name="status"),
        CheckConstraint("length(to_email) <= 320", name="to_email_length"),
        CheckConstraint("length(subject) BETWEEN 1 AND 500", name="subject_length"),
        CheckConstraint("length(error) <= 500", name="error_length"),
        CheckConstraint("octet_length(template_context::text) <= 65536", name="context_size"),
        ForeignKeyConstraint(
            ["firm_id", "request_id"],
            ["document_requests.firm_id", "document_requests.id"],
            ondelete="SET NULL (request_id)",
        ),
        ForeignKeyConstraint(
            ["firm_id", "client_id"],
            ["clients.firm_id", "clients.id"],
            ondelete="SET NULL (client_id)",
        ),
        Index(
            "ix_email_messages_firm_id_request_id_created_at",
            "firm_id",
            "request_id",
            "created_at",
        ),
        Index("ix_email_messages_firm_id_created_at", "firm_id", text("created_at DESC")),
        Index("ix_email_messages_firm_id_client_id", "firm_id", "client_id"),
        Index(
            "ix_email_messages_queued",
            "created_at",
            "id",
            postgresql_where=text("status = 'queued'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    request_id: Mapped[UUID | None]
    client_id: Mapped[UUID | None]
    to_email: Mapped[str] = mapped_column(CITEXT)
    kind: Mapped[str]
    template_name: Mapped[str]
    template_context: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    idempotency_key: Mapped[str] = mapped_column(unique=True)
    subject: Mapped[str]
    provider_message_id: Mapped[str | None] = mapped_column(unique=True)
    status: Mapped[str] = mapped_column(server_default="queued")
    error: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    sent_at: Mapped[datetime | None]
