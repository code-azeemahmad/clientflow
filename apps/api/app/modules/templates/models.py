"""Checklist templates and their items (docs/database.md §3.3).

RLS by firm. A firm's templates are copied from `app/seed/system_templates.json` at sign-up
(T3.2); a request copies a template's items, so editing a template never changes a sent
request. Items reference their template with `(firm_id, template_id)` (D-31).
"""

from datetime import datetime
from typing import Literal, get_args
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    SmallInteger,
    UniqueConstraint,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, check_in

TemplateRecurrence = Literal["none", "monthly", "quarterly", "annual"]
TEMPLATE_RECURRENCES = get_args(TemplateRecurrence)


class ChecklistTemplate(Base):
    __tablename__ = "checklist_templates"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 120", name="name_length"),
        CheckConstraint("length(description) <= 1000", name="description_length"),
        CheckConstraint(
            check_in("default_recurrence", TEMPLATE_RECURRENCES), name="default_recurrence"
        ),
        UniqueConstraint("firm_id", "name"),
        UniqueConstraint("firm_id", "id"),  # target of composite tenant FKs (D-31)
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    name: Mapped[str]
    description: Mapped[str | None]
    default_recurrence: Mapped[str] = mapped_column(server_default="none")
    is_archived: Mapped[bool] = mapped_column(server_default=false())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class TemplateItem(Base):
    __tablename__ = "template_items"
    __table_args__ = (
        CheckConstraint("length(title) BETWEEN 1 AND 200", name="title_length"),
        CheckConstraint("length(help_text) <= 1000", name="help_text_length"),
        CheckConstraint("position >= 0", name="position_non_negative"),
        CheckConstraint("length(expected_doc_type) <= 64", name="expected_doc_type_length"),
        ForeignKeyConstraint(
            ["firm_id", "template_id"],
            ["checklist_templates.firm_id", "checklist_templates.id"],
            ondelete="CASCADE",
        ),
        # Deferred: reordering swaps positions inside one transaction.
        UniqueConstraint("template_id", "position", deferrable=True, initially="DEFERRED"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    template_id: Mapped[UUID]
    title: Mapped[str]
    help_text: Mapped[str | None]
    expected_doc_type: Mapped[str] = mapped_column(server_default="other")  # seed/doc_types.json
    required: Mapped[bool] = mapped_column(server_default=true())
    allow_multiple: Mapped[bool] = mapped_column(server_default=true())
    position: Mapped[int] = mapped_column(SmallInteger)
