"""Clients of a firm: the people who receive document requests (docs/database.md §3.3).

RLS by firm. `UNIQUE (firm_id, id)` lets child tables reference a client together with its
firm (composite tenant FKs, decision D-31), so a row can never point at another firm's client.
"""

from datetime import datetime
from typing import Literal, get_args
from uuid import UUID

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, check_in

EmailStatus = Literal["ok", "bounced", "unsubscribed"]
EMAIL_STATUSES = get_args(EmailStatus)


class Client(Base):
    __tablename__ = "clients"
    __table_args__ = (
        CheckConstraint("length(display_name) BETWEEN 1 AND 200", name="display_name_length"),
        CheckConstraint("length(notes) <= 2000", name="notes_length"),
        CheckConstraint("length(email) <= 320", name="email_length"),
        CheckConstraint("length(phone) <= 40", name="phone_length"),
        CheckConstraint("length(external_ref) <= 100", name="external_ref_length"),
        # The AI check compares each with the names on a document: a short list (items: Pydantic).
        CheckConstraint("cardinality(secondary_names) <= 10", name="secondary_names_count"),
        CheckConstraint(check_in("email_status", EMAIL_STATUSES), name="email_status"),
        UniqueConstraint("firm_id", "id"),  # target of composite tenant FKs (D-31)
        # One live client per email; an archived client frees the address.
        Index(
            "uq_clients_firm_email",
            "firm_id",
            "email",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
        Index("ix_clients_firm_id_display_name", "firm_id", "display_name"),
        # Client search (`?q=`): substring/similarity match on the name.
        Index(
            "ix_clients_display_name_trgm",
            "display_name",
            postgresql_using="gin",
            postgresql_ops={"display_name": "gin_trgm_ops"},
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    display_name: Mapped[str]
    email: Mapped[str] = mapped_column(CITEXT)
    # Other names documents may carry (spouse, trading name); used by AI name matching.
    secondary_names: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )
    phone: Mapped[str | None]
    external_ref: Mapped[str | None]
    notes: Mapped[str | None]
    email_status: Mapped[str] = mapped_column(server_default="ok")
    archived_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
