"""Document requests, their checklist items and recurring series (docs/database.md §3.3).

RLS by firm. Links between tenant rows are composite `(firm_id, <x>_id)` FKs (D-31): the
database rejects a request for another firm's client even if a service forgets a filter.
`ON DELETE SET NULL (<col>)` clears only the id column, never `firm_id`. The assignee is a
`(firm_id, assigned_user_id)` FK onto `memberships`: only a current member can be assigned,
and removing the member unassigns. `created_by`/`reviewed_by` are history and reference
`users` (the service checks membership when it writes them).

Request status `complete` is derived by `requests/service.py::recompute_status()` (T3.5).
"""

from datetime import date, datetime, timedelta
from typing import Literal, get_args
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    UniqueConstraint,
    func,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, check_in

Recurrence = Literal["monthly", "quarterly", "annual"]
RequestStatus = Literal["draft", "sent", "in_progress", "complete", "cancelled"]
ItemStatus = Literal["missing", "received", "accepted", "rejected", "not_applicable", "na_proposed"]
RECURRENCES = get_args(Recurrence)
MAX_LEAD_DAYS = 30
REQUEST_STATUSES = get_args(RequestStatus)
ITEM_STATUSES = get_args(ItemStatus)


class RequestSeries(Base):
    """A recurring request. `next_period_start` is the day after the period the next request
    asks for: `recurrence.generate_due` creates and sends that request `lead_days` before it
    (found through `due_recurrences(today)`), due `due_offset_days` after the period ends."""

    __tablename__ = "request_series"
    __table_args__ = (
        CheckConstraint(check_in("recurrence", RECURRENCES), name="recurrence"),
        CheckConstraint("due_offset_days BETWEEN 1 AND 90", name="due_offset_days_range"),
        # Keep in step with MAX_LEAD_DAYS: due_recurrences() relies on it (migration 0005).
        CheckConstraint(f"lead_days BETWEEN 0 AND {MAX_LEAD_DAYS}", name="lead_days_range"),
        ForeignKeyConstraint(["firm_id", "client_id"], ["clients.firm_id", "clients.id"]),
        ForeignKeyConstraint(
            ["firm_id", "template_id"],
            ["checklist_templates.firm_id", "checklist_templates.id"],
            ondelete="SET NULL (template_id)",
        ),
        UniqueConstraint("firm_id", "id"),  # target of composite tenant FKs (D-31)
        Index(
            "ix_request_series_next_period_start",
            "next_period_start",
            postgresql_where=text("active"),
        ),
        Index("ix_request_series_firm_id_client_id", "firm_id", "client_id"),
        Index(
            "ix_request_series_firm_id_template_id",
            "firm_id",
            "template_id",
            postgresql_where=text("template_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    client_id: Mapped[UUID]
    template_id: Mapped[UUID | None]
    recurrence: Mapped[str]
    anchor_date: Mapped[date]
    due_offset_days: Mapped[int] = mapped_column(SmallInteger, server_default=text("14"))
    lead_days: Mapped[int] = mapped_column(SmallInteger, server_default=text("3"))
    next_period_start: Mapped[date]
    active: Mapped[bool] = mapped_column(server_default=true())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    @property
    def next_send_on(self) -> date:
        return self.next_period_start - timedelta(days=self.lead_days)


class DocumentRequest(Base):
    __tablename__ = "document_requests"
    __table_args__ = (
        CheckConstraint("length(title) BETWEEN 1 AND 200", name="title_length"),
        CheckConstraint(check_in("status", REQUEST_STATUSES), name="status"),
        CheckConstraint(
            "reminder_interval_days BETWEEN 1 AND 30", name="reminder_interval_days_range"
        ),
        CheckConstraint(
            "overdue_interval_days BETWEEN 1 AND 30", name="overdue_interval_days_range"
        ),
        CheckConstraint("max_reminders BETWEEN 0 AND 20", name="max_reminders_range"),
        CheckConstraint("reminder_count >= 0", name="reminder_count_non_negative"),
        CheckConstraint(
            "period_end IS NULL OR (period_start IS NOT NULL AND period_start <= period_end)",
            name="period_order",
        ),
        # A series request always has a period, so the unique key below can't be dodged by NULL.
        CheckConstraint(
            "series_id IS NULL OR period_start IS NOT NULL", name="series_period_required"
        ),
        ForeignKeyConstraint(["firm_id", "client_id"], ["clients.firm_id", "clients.id"]),
        ForeignKeyConstraint(
            ["firm_id", "series_id"],
            ["request_series.firm_id", "request_series.id"],
            ondelete="SET NULL (series_id)",
        ),
        ForeignKeyConstraint(
            ["firm_id", "assigned_user_id"],
            ["memberships.firm_id", "memberships.user_id"],
            ondelete="SET NULL (assigned_user_id)",
        ),
        UniqueConstraint("firm_id", "id"),  # target of composite tenant FKs (D-31)
        # One request per series period: makes recurrence generation idempotent. firm_id
        # first, so another firm's series id fails the FK, not this key (no existence probe).
        UniqueConstraint("firm_id", "series_id", "period_start"),
        Index(
            "ix_document_requests_firm_id_assigned_user_id",
            "firm_id",
            "assigned_user_id",
            postgresql_where=text("assigned_user_id IS NOT NULL"),
        ),
        Index("ix_document_requests_created_by", "created_by"),  # users FK lookups
        Index("ix_document_requests_firm_id_status_due_date", "firm_id", "status", "due_date"),
        Index(
            "ix_document_requests_firm_id_client_id_created_at",
            "firm_id",
            "client_id",
            text("created_at DESC"),
        ),
        Index(
            "ix_document_requests_next_reminder_at",
            "next_reminder_at",
            postgresql_where=text("status IN ('sent', 'in_progress') AND reminders_enabled"),
        ),
        Index(
            "ix_document_requests_purge_after",
            "purge_after",
            postgresql_where=text("purge_after IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    client_id: Mapped[UUID]
    series_id: Mapped[UUID | None]
    title: Mapped[str]
    period_start: Mapped[date | None]
    period_end: Mapped[date | None]
    due_date: Mapped[date]
    status: Mapped[str] = mapped_column(server_default="draft")
    assigned_user_id: Mapped[UUID | None]  # a current member: FK onto memberships
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    reminders_enabled: Mapped[bool] = mapped_column(server_default=true())
    reminder_interval_days: Mapped[int] = mapped_column(SmallInteger, server_default=text("3"))
    overdue_interval_days: Mapped[int] = mapped_column(SmallInteger, server_default=text("2"))
    send_on_due_date: Mapped[bool] = mapped_column(server_default=true())
    max_reminders: Mapped[int] = mapped_column(SmallInteger, server_default=text("6"))
    reminder_count: Mapped[int] = mapped_column(SmallInteger, server_default=text("0"))
    next_reminder_at: Mapped[datetime | None]
    last_reminder_at: Mapped[datetime | None]
    last_manual_nudge_at: Mapped[datetime | None]
    sent_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    cancelled_at: Mapped[datetime | None]
    purge_after: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class RequestItem(Base):
    """One checklist line of a request, copied from a template item or added ad hoc.

    `na_proposed`: the client said "I don't have this"; staff confirms (`not_applicable`) or
    reverts (`missing`).
    """

    __tablename__ = "request_items"
    __table_args__ = (
        CheckConstraint("length(title) BETWEEN 1 AND 200", name="title_length"),
        CheckConstraint("length(help_text) <= 1000", name="help_text_length"),
        CheckConstraint("length(status_note) <= 1000", name="status_note_length"),
        CheckConstraint("position >= 0", name="position_non_negative"),
        CheckConstraint("length(expected_doc_type) <= 64", name="expected_doc_type_length"),
        CheckConstraint(check_in("status", ITEM_STATUSES), name="status"),
        ForeignKeyConstraint(
            ["firm_id", "request_id"],
            ["document_requests.firm_id", "document_requests.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("firm_id", "id"),  # target of composite tenant FKs (D-31)
        # uploads.item_id: an upload's item always belongs to the upload's own request.
        UniqueConstraint("firm_id", "request_id", "id"),
        # Deferred: reordering swaps positions inside one transaction.
        UniqueConstraint("request_id", "position", deferrable=True, initially="DEFERRED"),
        Index("ix_request_items_firm_id_request_id_status", "firm_id", "request_id", "status"),
        Index(
            "ix_request_items_reviewed_by",
            "reviewed_by",
            postgresql_where=text("reviewed_by IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    request_id: Mapped[UUID]
    title: Mapped[str]
    help_text: Mapped[str | None]
    expected_doc_type: Mapped[str] = mapped_column(server_default="other")  # seed/doc_types.json
    required: Mapped[bool] = mapped_column(server_default=true())
    allow_multiple: Mapped[bool] = mapped_column(server_default=true())
    position: Mapped[int] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(server_default="missing")
    status_note: Mapped[str | None]
    reviewed_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
