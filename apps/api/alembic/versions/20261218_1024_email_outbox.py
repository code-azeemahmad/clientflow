"""0010 email outbox: email_messages, stale_queued_emails()

Revision ID: d0e24a963ce2
Revises: 99b20919e65e
Create Date: 2026-12-18 10:24:13.320313+00:00

Every email that carries no auth token is stored here first and sent by the `emails.send`
task (FR-EML-01). A row is committed as `queued` before its task is enqueued, so a broker
outage leaves it waiting; `emails.requeue_stale` finds those across firms through the definer
function (ids only).
"""

from collections.abc import Sequence

import sqlalchemy as sa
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

revision: str = "d0e24a963ce2"
down_revision: str | Sequence[str] | None = "99b20919e65e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KINDS = (
    "'request_initial', 'reminder', 'item_rejected', 'request_complete', 'member_invite', 'digest'"
)
_STATUSES = "'queued', 'sent', 'delivered', 'bounced', 'complained', 'failed', 'suppressed'"

# No firm filter: a deleted firm's email is picked up too and marked failed by the task.
STALE_QUEUED_EMAILS = DefinerFunction(
    name="stale_queued_emails",
    arguments="p_before timestamptz, p_limit integer",
    returns="TABLE (firm_id uuid, message_id uuid)",
    body="""
    SELECT e.firm_id, e.id
    FROM email_messages AS e
    WHERE e.status = 'queued'
      AND e.created_at < p_before
    ORDER BY e.created_at, e.id
    LIMIT greatest(p_limit, 0)
    """,
)


def upgrade() -> None:
    op.create_table(
        "email_messages",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=True),
        sa.Column("client_id", sa.Uuid(), nullable=True),
        sa.Column("to_email", postgresql.CITEXT(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("template_name", sa.Text(), nullable=False),
        sa.Column(
            "template_context",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("provider_message_id", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default="queued", nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"kind IN ({_KINDS})", name=op.f("ck_email_messages_kind")),
        sa.CheckConstraint(f"status IN ({_STATUSES})", name=op.f("ck_email_messages_status")),
        sa.CheckConstraint(
            "length(to_email) <= 320", name=op.f("ck_email_messages_to_email_length")
        ),
        sa.CheckConstraint(
            "length(subject) BETWEEN 1 AND 500", name=op.f("ck_email_messages_subject_length")
        ),
        sa.CheckConstraint("length(error) <= 500", name=op.f("ck_email_messages_error_length")),
        sa.CheckConstraint(
            "octet_length(template_context::text) <= 65536",
            name=op.f("ck_email_messages_context_size"),
        ),
        sa.ForeignKeyConstraint(
            ["firm_id"],
            ["firms.id"],
            name=op.f("fk_email_messages_firm_id_firms"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "request_id"],
            ["document_requests.firm_id", "document_requests.id"],
            name=op.f("fk_email_messages_firm_id_request_id_document_requests"),
            ondelete="SET NULL (request_id)",
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "client_id"],
            ["clients.firm_id", "clients.id"],
            name=op.f("fk_email_messages_firm_id_client_id_clients"),
            ondelete="SET NULL (client_id)",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_messages")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_email_messages_idempotency_key")),
        sa.UniqueConstraint(
            "provider_message_id", name=op.f("uq_email_messages_provider_message_id")
        ),
    )
    op.create_index(
        "ix_email_messages_firm_id_request_id_created_at",
        "email_messages",
        ["firm_id", "request_id", "created_at"],
    )
    op.create_index(
        "ix_email_messages_firm_id_created_at",
        "email_messages",
        ["firm_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_email_messages_firm_id_client_id", "email_messages", ["firm_id", "client_id"]
    )
    op.create_index(
        "ix_email_messages_queued",
        "email_messages",
        ["created_at", "id"],
        postgresql_where=sa.text("status = 'queued'"),
    )
    enable_rls("email_messages")
    grant_definer_select("email_messages")
    create_definer_function(STALE_QUEUED_EMAILS)


def downgrade() -> None:
    drop_definer_function(STALE_QUEUED_EMAILS)
    revoke_definer_select("email_messages")
    op.drop_table("email_messages")
