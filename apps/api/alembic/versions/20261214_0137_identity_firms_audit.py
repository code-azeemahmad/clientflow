"""0001 identity, firms, audit: users, sessions, auth tokens, MFA recovery codes, webhook
events, firms, memberships, audit events (docs/database.md §3) + pre-tenant functions

Revision ID: 70398c59f78f
Revises: df00ec90f70e
Create Date: 2026-12-14 01:37:35.078760+00:00

RLS (enabled + forced): firms (on `id`), memberships, audit_events. sessions and auth_tokens
carry firm_id but are read before the tenant is known (RLS allow-list, database.md §5).
audit_events is append-only for the app. Definer functions: resolve_session,
memberships_for_user (database.md §4).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from helpers.extensions import create_extension, drop_extension
from helpers.functions import (
    APP_ROLE,
    DefinerFunction,
    create_definer_function,
    drop_definer_function,
    grant_definer_select,
    revoke_definer_select,
)
from helpers.rls import enable_rls
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "70398c59f78f"
down_revision: str | Sequence[str] | None = "df00ec90f70e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Staff auth dependency: the live session for a cookie hash. Checked here as defence in depth:
# expiry, revocation, a live (and unexpired demo) firm and a current membership. Idle timeout
# and MFA policy are checked by the service.
RESOLVE_SESSION = DefinerFunction(
    name="resolve_session",
    arguments="p_hash bytea",
    returns=(
        "TABLE (session_id uuid, user_id uuid, firm_id uuid, mfa_verified boolean,"
        " expires_at timestamptz)"
    ),
    body="""
    SELECT s.id, s.user_id, s.firm_id, s.mfa_verified, s.expires_at
    FROM sessions AS s
    JOIN firms AS f ON f.id = s.firm_id
    JOIN memberships AS m ON m.firm_id = s.firm_id AND m.user_id = s.user_id
    WHERE s.token_hash = p_hash AND s.revoked_at IS NULL AND s.expires_at > now()
      AND f.deleted_at IS NULL AND (NOT f.is_demo OR f.demo_expires_at > now())
    """,
)
# Login: the firms a user may pick (memberships are RLS-protected per firm).
MEMBERSHIPS_FOR_USER = DefinerFunction(
    name="memberships_for_user",
    arguments="p_user uuid",
    returns="TABLE (firm_id uuid, role text)",
    body="""
    SELECT m.firm_id, m.role
    FROM memberships AS m
    JOIN firms AS f ON f.id = m.firm_id
    WHERE m.user_id = p_user AND f.deleted_at IS NULL
    ORDER BY m.created_at, m.firm_id
    """,
)
FUNCTIONS = (RESOLVE_SESSION, MEMBERSHIPS_FOR_USER)
DEFINER_TABLES = ("sessions", "memberships", "firms")


def upgrade() -> None:
    create_extension("citext")  # users.email, auth_tokens.email
    op.create_table(
        "firms",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("country", sa.CHAR(length=2), server_default="GB", nullable=False),
        sa.Column("timezone", sa.Text(), server_default="Europe/London", nullable=False),
        sa.Column("ai_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("ai_auto_accept", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "ai_confidence_threshold",
            sa.Numeric(precision=3, scale=2),
            server_default=sa.text("0.90"),
            nullable=False,
        ),
        sa.Column(
            "retention_months", sa.SmallInteger(), server_default=sa.text("12"), nullable=False
        ),
        sa.Column(
            "reminder_defaults",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "storage_bytes_used", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("plan_code", sa.Text(), server_default="trial", nullable=False),
        sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_demo", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("demo_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "demo_uploads_used", sa.SmallInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("demo_ai_used", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "plan_code IN ('trial', 'solo', 'practice', 'firm', 'demo')",
            name=op.f("ck_firms_plan_code"),
        ),
        sa.CheckConstraint(
            "NOT is_demo OR demo_expires_at IS NOT NULL", name=op.f("ck_firms_demo_expiry")
        ),
        sa.CheckConstraint(
            "ai_confidence_threshold BETWEEN 0.50 AND 0.99",
            name=op.f("ck_firms_ai_confidence_threshold_range"),
        ),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 120", name=op.f("ck_firms_name_length")),
        sa.CheckConstraint(
            "slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$' AND length(slug) <= 63",
            name=op.f("ck_firms_slug_format"),
        ),
        sa.CheckConstraint(
            "retention_months BETWEEN 3 AND 24", name=op.f("ck_firms_retention_months_range")
        ),
        sa.CheckConstraint(
            "storage_bytes_used >= 0", name=op.f("ck_firms_storage_bytes_used_non_negative")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_firms")),
        sa.UniqueConstraint("slug", name=op.f("uq_firms_slug")),
    )
    op.create_index(
        "ix_firms_demo_expires_at",
        "firms",
        ["demo_expires_at"],
        unique=False,
        postgresql_where=sa.text("is_demo"),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("email", postgresql.CITEXT(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=True),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mfa_secret_enc", sa.LargeBinary(), nullable=True),
        sa.Column("mfa_enabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failed_login_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(full_name) <= 120", name=op.f("ck_users_full_name_length")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.create_table(
        "webhook_events",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("event_id", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_webhook_events")),
        sa.UniqueConstraint(
            "provider", "event_id", name=op.f("uq_webhook_events_provider_event_id")
        ),
    )
    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("actor_kind", sa.Text(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=True),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "actor_kind IN ('user', 'client', 'system')", name=op.f("ck_audit_events_actor_kind")
        ),
        sa.CheckConstraint(
            "length(user_agent) <= 512", name=op.f("ck_audit_events_user_agent_length")
        ),
        sa.ForeignKeyConstraint(
            ["firm_id"],
            ["firms.id"],
            name=op.f("fk_audit_events_firm_id_firms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
    )
    op.create_index(
        "ix_audit_events_firm_id_created_at",
        "audit_events",
        ["firm_id", sa.literal_column("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_audit_events_firm_id_entity_type_entity_id",
        "audit_events",
        ["firm_id", "entity_type", "entity_id"],
        unique=False,
    )
    op.create_table(
        "auth_tokens",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("firm_id", sa.Uuid(), nullable=True),
        sa.Column("email", postgresql.CITEXT(), nullable=True),
        sa.Column("role", sa.Text(), nullable=True),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "purpose IN ('verify_email', 'reset_password', 'invite')",
            name=op.f("ck_auth_tokens_purpose"),
        ),
        sa.CheckConstraint("role IN ('owner', 'staff')", name=op.f("ck_auth_tokens_role")),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name=op.f("ck_auth_tokens_token_hash_sha256")
        ),
        sa.CheckConstraint(
            "purpose <> 'invite'"
            " OR (firm_id IS NOT NULL AND email IS NOT NULL AND role IS NOT NULL)",
            name=op.f("ck_auth_tokens_invite_fields"),
        ),
        sa.CheckConstraint(
            "purpose = 'invite' OR user_id IS NOT NULL", name=op.f("ck_auth_tokens_user_fields")
        ),
        sa.ForeignKeyConstraint(
            ["firm_id"], ["firms.id"], name=op.f("fk_auth_tokens_firm_id_firms"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_auth_tokens_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_auth_tokens_token_hash")),
    )
    op.create_table(
        "memberships",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("role IN ('owner', 'staff')", name=op.f("ck_memberships_role")),
        sa.ForeignKeyConstraint(
            ["firm_id"], ["firms.id"], name=op.f("fk_memberships_firm_id_firms"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_memberships_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memberships")),
        sa.UniqueConstraint("firm_id", "user_id", name=op.f("uq_memberships_firm_id_user_id")),
    )
    op.create_index(op.f("ix_memberships_user_id"), "memberships", ["user_id"], unique=False)
    op.create_table(
        "mfa_recovery_codes",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.LargeBinary(), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_mfa_recovery_codes_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mfa_recovery_codes")),
    )
    op.create_index(
        op.f("ix_mfa_recovery_codes_user_id"), "mfa_recovery_codes", ["user_id"], unique=False
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("mfa_verified", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["firm_id"], ["firms.id"], name=op.f("fk_sessions_firm_id_firms"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_sessions_user_id_users"), ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name=op.f("ck_sessions_token_hash_sha256")
        ),
        sa.CheckConstraint("length(user_agent) <= 512", name=op.f("ck_sessions_user_agent_length")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sessions")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_sessions_token_hash")),
    )
    op.create_index(op.f("ix_sessions_expires_at"), "sessions", ["expires_at"], unique=False)
    op.create_index(op.f("ix_sessions_user_id"), "sessions", ["user_id"], unique=False)

    enable_rls("firms", column="id")
    enable_rls("memberships")
    enable_rls("audit_events")
    # Append-only: the default privileges granted UPDATE/DELETE (TRUNCATE was never granted).
    op.execute(f"REVOKE UPDATE, DELETE ON audit_events FROM {APP_ROLE}")
    # INSERT into an identity column needs no sequence rights; this stops nextval() id burning.
    op.execute(f"REVOKE USAGE, SELECT ON SEQUENCE audit_events_id_seq FROM {APP_ROLE}")  # noqa: S608
    # Deleting an idempotency row would let a captured, signed event be processed again.
    op.execute(f"REVOKE DELETE ON webhook_events FROM {APP_ROLE}")

    grant_definer_select(*DEFINER_TABLES)
    for function in FUNCTIONS:
        create_definer_function(function)


def downgrade() -> None:
    for function in reversed(FUNCTIONS):
        drop_definer_function(function)
    revoke_definer_select(*DEFINER_TABLES)
    # Policies and grants go with their tables.
    op.drop_index(op.f("ix_sessions_user_id"), table_name="sessions")
    op.drop_index(op.f("ix_sessions_expires_at"), table_name="sessions")
    op.drop_table("sessions")
    op.drop_index(op.f("ix_mfa_recovery_codes_user_id"), table_name="mfa_recovery_codes")
    op.drop_table("mfa_recovery_codes")
    op.drop_index(op.f("ix_memberships_user_id"), table_name="memberships")
    op.drop_table("memberships")
    op.drop_table("auth_tokens")
    op.drop_index("ix_audit_events_firm_id_entity_type_entity_id", table_name="audit_events")
    op.drop_index("ix_audit_events_firm_id_created_at", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_table("webhook_events")
    op.drop_table("users")
    op.drop_index(
        "ix_firms_demo_expires_at", table_name="firms", postgresql_where=sa.text("is_demo")
    )
    op.drop_table("firms")
    drop_extension("citext")
