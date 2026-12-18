"""0005 core domain: clients, checklist templates and items, request series, document
requests and items, notifications (docs/database.md §3.3) + due_recurrences()

Revision ID: 76b8ee213988
Revises: edd90e1f1e78
Create Date: 2026-12-15 16:21:11.683521+00:00

Every table has RLS enabled + forced (tenant_isolation on firm_id). Links between tenant rows
are composite (firm_id, <x>_id) FKs onto UNIQUE (firm_id, id) (D-31): FK checks ignore RLS, so
a plain FK would let one firm's row point at another firm's client. The assignee and the
notification recipient are (firm_id, user_id) FKs onto memberships, so they are always current
members. `ON DELETE SET NULL (col)` (PG 15+) clears only the id column, never firm_id.
pg_trgm backs client name search.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from helpers.extensions import create_extension, drop_extension
from helpers.functions import (
    DefinerFunction,
    create_definer_function,
    drop_definer_function,
    grant_definer_select,
    revoke_definer_select,
)
from helpers.rls import enable_rls
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "76b8ee213988"
down_revision: str | Sequence[str] | None = "edd90e1f1e78"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# recurrence.generate_due (T5.4): up to p_limit series whose next request is due to be
# created (today is within lead_days of next_period_start), oldest period first. Same
# live-firm filter as resolve_session(). `p_today + 30` is the maximum lead_days
# (requests.models.MAX_LEAD_DAYS, ck_request_series_lead_days_range) and only lets the partial
# index prune: widening that CHECK without changing it here would silently skip series.
DUE_RECURRENCES = DefinerFunction(
    name="due_recurrences",
    arguments="p_today date, p_limit integer",
    returns="TABLE (firm_id uuid, series_id uuid)",
    body="""
    SELECT rs.firm_id, rs.id
    FROM request_series AS rs
    JOIN firms AS f ON f.id = rs.firm_id
    WHERE rs.active AND rs.next_period_start - rs.lead_days <= p_today
      AND rs.next_period_start <= p_today + 30
      AND f.deleted_at IS NULL AND (NOT f.is_demo OR f.demo_expires_at > now())
    ORDER BY rs.next_period_start, rs.id
    LIMIT p_limit
    """,
)
DEFINER_TABLES = ("request_series",)  # firms: granted in 0001
TABLES = (
    "clients",
    "checklist_templates",
    "template_items",
    "request_series",
    "document_requests",
    "request_items",
    "notifications",
)


def upgrade() -> None:
    create_extension("pg_trgm")  # ix_clients_display_name_trgm
    op.create_table(
        "checklist_templates",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("default_recurrence", sa.Text(), server_default="none", nullable=False),
        sa.Column("is_archived", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "default_recurrence IN ('none', 'monthly', 'quarterly', 'annual')",
            name=op.f("ck_checklist_templates_default_recurrence"),
        ),
        sa.CheckConstraint(
            "length(description) <= 1000", name=op.f("ck_checklist_templates_description_length")
        ),
        sa.CheckConstraint(
            "length(name) BETWEEN 1 AND 120", name=op.f("ck_checklist_templates_name_length")
        ),
        sa.ForeignKeyConstraint(
            ["firm_id"],
            ["firms.id"],
            name=op.f("fk_checklist_templates_firm_id_firms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_checklist_templates")),
        sa.UniqueConstraint("firm_id", "id", name=op.f("uq_checklist_templates_firm_id_id")),
        sa.UniqueConstraint("firm_id", "name", name=op.f("uq_checklist_templates_firm_id_name")),
    )
    op.create_table(
        "clients",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("email", postgresql.CITEXT(), nullable=False),
        sa.Column(
            "secondary_names",
            sa.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("phone", sa.Text(), nullable=True),
        sa.Column("external_ref", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("email_status", sa.Text(), server_default="ok", nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "email_status IN ('ok', 'bounced', 'unsubscribed')",
            name=op.f("ck_clients_email_status"),
        ),
        sa.CheckConstraint(
            "cardinality(secondary_names) <= 10", name=op.f("ck_clients_secondary_names_count")
        ),
        sa.CheckConstraint(
            "length(display_name) BETWEEN 1 AND 200", name=op.f("ck_clients_display_name_length")
        ),
        sa.CheckConstraint("length(email) <= 320", name=op.f("ck_clients_email_length")),
        sa.CheckConstraint(
            "length(external_ref) <= 100", name=op.f("ck_clients_external_ref_length")
        ),
        sa.CheckConstraint("length(notes) <= 2000", name=op.f("ck_clients_notes_length")),
        sa.CheckConstraint("length(phone) <= 40", name=op.f("ck_clients_phone_length")),
        sa.ForeignKeyConstraint(
            ["firm_id"], ["firms.id"], name=op.f("fk_clients_firm_id_firms"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clients")),
        sa.UniqueConstraint("firm_id", "id", name=op.f("uq_clients_firm_id_id")),
    )
    op.create_index(
        "ix_clients_display_name_trgm",
        "clients",
        ["display_name"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"display_name": "gin_trgm_ops"},
    )
    op.create_index(
        "ix_clients_firm_id_display_name", "clients", ["firm_id", "display_name"], unique=False
    )
    op.create_index(
        "uq_clients_firm_email",
        "clients",
        ["firm_id", "email"],
        unique=True,
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.create_table(
        "notifications",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("link_path", sa.Text(), nullable=True),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "link_path ~ '^(/[A-Za-z0-9_~-][A-Za-z0-9._~-]*)+/?(\\?[A-Za-z0-9._~=&-]*)?$'",
            name=op.f("ck_notifications_link_path_in_app"),
        ),
        sa.CheckConstraint(
            "length(kind) BETWEEN 1 AND 64", name=op.f("ck_notifications_kind_length")
        ),
        sa.CheckConstraint(
            "length(link_path) <= 500", name=op.f("ck_notifications_link_path_length")
        ),
        sa.CheckConstraint(
            "length(title) BETWEEN 1 AND 200", name=op.f("ck_notifications_title_length")
        ),
        sa.CheckConstraint(
            "octet_length(payload::text) <= 4096", name=op.f("ck_notifications_payload_size")
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "user_id"],
            ["memberships.firm_id", "memberships.user_id"],
            name=op.f("fk_notifications_firm_id_memberships"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["firm_id"],
            ["firms.id"],
            name=op.f("fk_notifications_firm_id_firms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notifications")),
    )
    op.create_index(
        "ix_notifications_firm_id_user_id_read_at_created_at",
        "notifications",
        ["firm_id", "user_id", "read_at", sa.literal_column("created_at DESC")],
        unique=False,
    )
    op.create_table(
        "request_series",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("template_id", sa.Uuid(), nullable=True),
        sa.Column("recurrence", sa.Text(), nullable=False),
        sa.Column("anchor_date", sa.Date(), nullable=False),
        sa.Column(
            "due_offset_days", sa.SmallInteger(), server_default=sa.text("14"), nullable=False
        ),
        sa.Column("lead_days", sa.SmallInteger(), server_default=sa.text("3"), nullable=False),
        sa.Column("next_period_start", sa.Date(), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "recurrence IN ('monthly', 'quarterly', 'annual')",
            name=op.f("ck_request_series_recurrence"),
        ),
        sa.CheckConstraint(
            "due_offset_days BETWEEN 1 AND 90", name=op.f("ck_request_series_due_offset_days_range")
        ),
        sa.CheckConstraint(
            "lead_days BETWEEN 0 AND 30", name=op.f("ck_request_series_lead_days_range")
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "client_id"],
            ["clients.firm_id", "clients.id"],
            name=op.f("fk_request_series_firm_id_clients"),
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "template_id"],
            ["checklist_templates.firm_id", "checklist_templates.id"],
            name=op.f("fk_request_series_firm_id_checklist_templates"),
            ondelete="SET NULL (template_id)",
        ),
        sa.ForeignKeyConstraint(
            ["firm_id"],
            ["firms.id"],
            name=op.f("fk_request_series_firm_id_firms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_request_series")),
        sa.UniqueConstraint("firm_id", "id", name=op.f("uq_request_series_firm_id_id")),
    )
    op.create_index(
        "ix_request_series_firm_id_client_id",
        "request_series",
        ["firm_id", "client_id"],
        unique=False,
    )
    op.create_index(
        "ix_request_series_firm_id_template_id",
        "request_series",
        ["firm_id", "template_id"],
        unique=False,
        postgresql_where=sa.text("template_id IS NOT NULL"),
    )
    op.create_index(
        "ix_request_series_next_period_start",
        "request_series",
        ["next_period_start"],
        unique=False,
        postgresql_where=sa.text("active"),
    )
    op.create_table(
        "template_items",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("template_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("help_text", sa.Text(), nullable=True),
        sa.Column("expected_doc_type", sa.Text(), server_default="other", nullable=False),
        sa.Column("required", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("allow_multiple", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint(
            "length(expected_doc_type) <= 64",
            name=op.f("ck_template_items_expected_doc_type_length"),
        ),
        sa.CheckConstraint(
            "length(help_text) <= 1000", name=op.f("ck_template_items_help_text_length")
        ),
        sa.CheckConstraint(
            "length(title) BETWEEN 1 AND 200", name=op.f("ck_template_items_title_length")
        ),
        sa.CheckConstraint("position >= 0", name=op.f("ck_template_items_position_non_negative")),
        sa.ForeignKeyConstraint(
            ["firm_id", "template_id"],
            ["checklist_templates.firm_id", "checklist_templates.id"],
            name=op.f("fk_template_items_firm_id_checklist_templates"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["firm_id"],
            ["firms.id"],
            name=op.f("fk_template_items_firm_id_firms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_template_items")),
        sa.UniqueConstraint(
            "template_id",
            "position",
            deferrable=True,
            initially="DEFERRED",
            name=op.f("uq_template_items_template_id_position"),
        ),
    )
    op.create_table(
        "document_requests",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("series_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), server_default="draft", nullable=False),
        sa.Column("assigned_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "reminders_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "reminder_interval_days", sa.SmallInteger(), server_default=sa.text("3"), nullable=False
        ),
        sa.Column(
            "overdue_interval_days", sa.SmallInteger(), server_default=sa.text("2"), nullable=False
        ),
        sa.Column("send_on_due_date", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("max_reminders", sa.SmallInteger(), server_default=sa.text("6"), nullable=False),
        sa.Column("reminder_count", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("next_reminder_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_reminder_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_manual_nudge_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("purge_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'sent', 'in_progress', 'complete', 'cancelled')",
            name=op.f("ck_document_requests_status"),
        ),
        sa.CheckConstraint(
            "length(title) BETWEEN 1 AND 200", name=op.f("ck_document_requests_title_length")
        ),
        sa.CheckConstraint(
            "max_reminders BETWEEN 0 AND 20", name=op.f("ck_document_requests_max_reminders_range")
        ),
        sa.CheckConstraint(
            "overdue_interval_days BETWEEN 1 AND 30",
            name=op.f("ck_document_requests_overdue_interval_days_range"),
        ),
        sa.CheckConstraint(
            "period_end IS NULL OR (period_start IS NOT NULL AND period_start <= period_end)",
            name=op.f("ck_document_requests_period_order"),
        ),
        sa.CheckConstraint(
            "reminder_count >= 0", name=op.f("ck_document_requests_reminder_count_non_negative")
        ),
        sa.CheckConstraint(
            "reminder_interval_days BETWEEN 1 AND 30",
            name=op.f("ck_document_requests_reminder_interval_days_range"),
        ),
        sa.CheckConstraint(
            "series_id IS NULL OR period_start IS NOT NULL",
            name=op.f("ck_document_requests_series_period_required"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_document_requests_created_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "assigned_user_id"],
            ["memberships.firm_id", "memberships.user_id"],
            name=op.f("fk_document_requests_firm_id_memberships"),
            ondelete="SET NULL (assigned_user_id)",
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "client_id"],
            ["clients.firm_id", "clients.id"],
            name=op.f("fk_document_requests_firm_id_clients"),
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "series_id"],
            ["request_series.firm_id", "request_series.id"],
            name=op.f("fk_document_requests_firm_id_request_series"),
            ondelete="SET NULL (series_id)",
        ),
        sa.ForeignKeyConstraint(
            ["firm_id"],
            ["firms.id"],
            name=op.f("fk_document_requests_firm_id_firms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_requests")),
        sa.UniqueConstraint("firm_id", "id", name=op.f("uq_document_requests_firm_id_id")),
        sa.UniqueConstraint(
            "firm_id",
            "series_id",
            "period_start",
            name=op.f("uq_document_requests_firm_id_series_id_period_start"),
        ),
    )
    op.create_index(
        "ix_document_requests_created_by", "document_requests", ["created_by"], unique=False
    )
    op.create_index(
        "ix_document_requests_firm_id_assigned_user_id",
        "document_requests",
        ["firm_id", "assigned_user_id"],
        unique=False,
        postgresql_where=sa.text("assigned_user_id IS NOT NULL"),
    )
    op.create_index(
        "ix_document_requests_firm_id_client_id_created_at",
        "document_requests",
        ["firm_id", "client_id", sa.literal_column("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_document_requests_firm_id_status_due_date",
        "document_requests",
        ["firm_id", "status", "due_date"],
        unique=False,
    )
    op.create_index(
        "ix_document_requests_next_reminder_at",
        "document_requests",
        ["next_reminder_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('sent', 'in_progress') AND reminders_enabled"),
    )
    op.create_index(
        "ix_document_requests_purge_after",
        "document_requests",
        ["purge_after"],
        unique=False,
        postgresql_where=sa.text("purge_after IS NOT NULL"),
    )
    op.create_table(
        "request_items",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("help_text", sa.Text(), nullable=True),
        sa.Column("expected_doc_type", sa.Text(), server_default="other", nullable=False),
        sa.Column("required", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("allow_multiple", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("status", sa.Text(), server_default="missing", nullable=False),
        sa.Column("status_note", sa.Text(), nullable=True),
        sa.Column("reviewed_by", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('missing', 'received', 'accepted', 'rejected', 'not_applicable',"
            " 'na_proposed')",
            name=op.f("ck_request_items_status"),
        ),
        sa.CheckConstraint(
            "length(expected_doc_type) <= 64",
            name=op.f("ck_request_items_expected_doc_type_length"),
        ),
        sa.CheckConstraint(
            "length(help_text) <= 1000", name=op.f("ck_request_items_help_text_length")
        ),
        sa.CheckConstraint(
            "length(status_note) <= 1000", name=op.f("ck_request_items_status_note_length")
        ),
        sa.CheckConstraint(
            "length(title) BETWEEN 1 AND 200", name=op.f("ck_request_items_title_length")
        ),
        sa.CheckConstraint("position >= 0", name=op.f("ck_request_items_position_non_negative")),
        sa.ForeignKeyConstraint(
            ["firm_id", "request_id"],
            ["document_requests.firm_id", "document_requests.id"],
            name=op.f("fk_request_items_firm_id_document_requests"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["firm_id"],
            ["firms.id"],
            name=op.f("fk_request_items_firm_id_firms"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by"], ["users.id"], name=op.f("fk_request_items_reviewed_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_request_items")),
        sa.UniqueConstraint("firm_id", "id", name=op.f("uq_request_items_firm_id_id")),
        sa.UniqueConstraint(
            "request_id",
            "position",
            deferrable=True,
            initially="DEFERRED",
            name=op.f("uq_request_items_request_id_position"),
        ),
    )
    op.create_index(
        "ix_request_items_firm_id_request_id_status",
        "request_items",
        ["firm_id", "request_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_request_items_reviewed_by",
        "request_items",
        ["reviewed_by"],
        unique=False,
        postgresql_where=sa.text("reviewed_by IS NOT NULL"),
    )
    for table in TABLES:
        enable_rls(table)
    grant_definer_select(*DEFINER_TABLES)
    create_definer_function(DUE_RECURRENCES)


def downgrade() -> None:
    drop_definer_function(DUE_RECURRENCES)
    revoke_definer_select(*DEFINER_TABLES)
    # Policies and grants go with their tables.
    op.drop_index(
        "ix_request_items_reviewed_by",
        table_name="request_items",
        postgresql_where=sa.text("reviewed_by IS NOT NULL"),
    )
    op.drop_index("ix_request_items_firm_id_request_id_status", table_name="request_items")
    op.drop_table("request_items")
    op.drop_index(
        "ix_document_requests_purge_after",
        table_name="document_requests",
        postgresql_where=sa.text("purge_after IS NOT NULL"),
    )
    op.drop_index(
        "ix_document_requests_next_reminder_at",
        table_name="document_requests",
        postgresql_where=sa.text("status IN ('sent', 'in_progress') AND reminders_enabled"),
    )
    op.drop_index("ix_document_requests_firm_id_status_due_date", table_name="document_requests")
    op.drop_index(
        "ix_document_requests_firm_id_client_id_created_at", table_name="document_requests"
    )
    op.drop_index(
        "ix_document_requests_firm_id_assigned_user_id",
        table_name="document_requests",
        postgresql_where=sa.text("assigned_user_id IS NOT NULL"),
    )
    op.drop_index("ix_document_requests_created_by", table_name="document_requests")
    op.drop_table("document_requests")
    op.drop_table("template_items")
    op.drop_index(
        "ix_request_series_next_period_start",
        table_name="request_series",
        postgresql_where=sa.text("active"),
    )
    op.drop_index(
        "ix_request_series_firm_id_template_id",
        table_name="request_series",
        postgresql_where=sa.text("template_id IS NOT NULL"),
    )
    op.drop_index("ix_request_series_firm_id_client_id", table_name="request_series")
    op.drop_table("request_series")
    op.drop_index("ix_notifications_firm_id_user_id_read_at_created_at", table_name="notifications")
    op.drop_table("notifications")
    op.drop_index(
        "uq_clients_firm_email",
        table_name="clients",
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.drop_index("ix_clients_firm_id_display_name", table_name="clients")
    op.drop_index(
        "ix_clients_display_name_trgm",
        table_name="clients",
        postgresql_using="gin",
        postgresql_ops={"display_name": "gin_trgm_ops"},
    )
    op.drop_table("clients")
    op.drop_table("checklist_templates")
    drop_extension("pg_trgm")
