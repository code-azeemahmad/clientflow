"""0006 portal and uploads: portal_links, portal_sessions, uploads (docs/database.md §3.3) +
resolve_portal_token(), resolve_portal_session(), stale_pending_uploads()

Revision ID: 7b5374171604
Revises: 76b8ee213988
Create Date: 2026-12-16 10:16:34.761758+00:00

Every table has RLS enabled + forced. Links between tenant rows are composite FKs (D-31), and
where a row names both a request and something inside it, the FK covers all three columns
(D-35): an upload's item and link, and a portal session's link, belong to the row's own request.
request_items and portal_links gain the UNIQUE (firm_id, request_id, id) keys those FKs need.
A request has at most one live (unrevoked) portal link. The upload object key is tied to the
row's ids by a CHECK, so a row cannot point at another firm's or request's object.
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

revision: str = "7b5374171604"
down_revision: str | Sequence[str] | None = "76b8ee213988"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# POST /portal/session: the live link for a token hash. A link is live until revoked (rotate,
# cancel) or expired (due date + 14 days); draft and cancelled requests never open a portal.
# The client is the request's client and must not be archived (archiving ends portal access).
# Same live-firm filter as resolve_session().
RESOLVE_PORTAL_TOKEN = DefinerFunction(
    name="resolve_portal_token",
    arguments="p_hash bytea",
    returns="TABLE (link_id uuid, firm_id uuid, request_id uuid, client_id uuid)",
    body="""
    SELECT pl.id, pl.firm_id, pl.request_id, dr.client_id
    FROM portal_links AS pl
    JOIN document_requests AS dr ON dr.firm_id = pl.firm_id AND dr.id = pl.request_id
    JOIN clients AS c ON c.firm_id = dr.firm_id AND c.id = dr.client_id
    JOIN firms AS f ON f.id = pl.firm_id
    WHERE pl.token_hash = p_hash AND pl.revoked_at IS NULL AND pl.expires_at > now()
      AND dr.status NOT IN ('draft', 'cancelled') AND c.archived_at IS NULL
      AND f.deleted_at IS NULL AND (NOT f.is_demo OR f.demo_expires_at > now())
    """,
)
# Portal dependency: the live portal session for a cookie hash. A client session dies with its
# link (revoked, expired) and never opens a draft; a staff preview (which may show a draft) has no
# link and dies with the membership (FK). Both end when the client is archived. The service moves
# the 2 h sliding expiry forward, within the absolute cap of ck_portal_sessions_max_lifetime.
RESOLVE_PORTAL_SESSION = DefinerFunction(
    name="resolve_portal_session",
    arguments="p_hash bytea",
    returns="TABLE (portal_session_id uuid, firm_id uuid, request_id uuid)",
    body="""
    SELECT ps.id, ps.firm_id, ps.request_id
    FROM portal_sessions AS ps
    JOIN document_requests AS dr ON dr.firm_id = ps.firm_id AND dr.id = ps.request_id
    JOIN clients AS c ON c.firm_id = dr.firm_id AND c.id = dr.client_id
    JOIN firms AS f ON f.id = ps.firm_id
    LEFT JOIN portal_links AS pl ON pl.firm_id = ps.firm_id AND pl.id = ps.link_id
    WHERE ps.token_hash = p_hash AND ps.expires_at > now()
      AND dr.status <> 'cancelled' AND c.archived_at IS NULL
      AND (ps.link_id IS NULL
           OR (dr.status <> 'draft' AND pl.revoked_at IS NULL AND pl.expires_at > now()))
      AND f.deleted_at IS NULL AND (NOT f.is_demo OR f.demo_expires_at > now())
    """,
)
# uploads.expire_pending (hourly): up to p_limit uploads still waiting for their PUT that were
# created before p_before, oldest first. No firm filter: deleted firms' objects are cleaned too.
# A NULL or negative p_limit returns nothing (never an unbounded scan).
STALE_PENDING_UPLOADS = DefinerFunction(
    name="stale_pending_uploads",
    arguments="p_before timestamptz, p_limit integer",
    returns="TABLE (firm_id uuid, upload_id uuid)",
    body="""
    SELECT u.firm_id, u.id
    FROM uploads AS u
    WHERE u.status = 'pending_upload' AND u.created_at < p_before
    ORDER BY u.created_at, u.id
    LIMIT greatest(p_limit, 0)
    """,
)
FUNCTIONS = (RESOLVE_PORTAL_TOKEN, RESOLVE_PORTAL_SESSION, STALE_PENDING_UPLOADS)
DEFINER_TABLES = ("portal_links", "portal_sessions", "uploads", "document_requests", "clients")
TABLES = ("portal_links", "portal_sessions", "uploads")
# Frozen copy of the rule in app/modules/uploads/models.py (migrations never import app code).
OBJECT_KEY_SQL = "'firms/' || firm_id::text || '/req/' || request_id::text || '/' || id::text"


def _created_at() -> sa.Column[object]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _firm_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["firm_id"], ["firms.id"], name=op.f(f"fk_{table}_firm_id_firms"), ondelete="CASCADE"
    )


def _request_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["firm_id", "request_id"],
        ["document_requests.firm_id", "document_requests.id"],
        name=op.f(f"fk_{table}_firm_id_document_requests"),
        ondelete="CASCADE",
    )


def _create_portal_links() -> None:
    op.create_table(
        "portal_links",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("use_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        _created_at(),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name=op.f("ck_portal_links_token_hash_sha256")
        ),
        sa.CheckConstraint("use_count >= 0", name=op.f("ck_portal_links_use_count_non_negative")),
        _request_fk("portal_links"),
        _firm_fk("portal_links"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_portal_links")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_portal_links_token_hash")),
        sa.UniqueConstraint(
            "firm_id", "request_id", "id", name=op.f("uq_portal_links_firm_id_request_id_id")
        ),
    )
    op.create_index(
        "uq_portal_links_live_request",
        "portal_links",
        ["firm_id", "request_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )


def _create_portal_sessions() -> None:
    op.create_table(
        "portal_sessions",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("link_id", sa.Uuid(), nullable=True),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_staff", sa.Uuid(), nullable=True),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        _created_at(),
        sa.CheckConstraint(
            "(link_id IS NULL) <> (created_by_staff IS NULL)",
            name=op.f("ck_portal_sessions_link_xor_preview"),
        ),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name=op.f("ck_portal_sessions_token_hash_sha256")
        ),
        sa.CheckConstraint(
            "length(user_agent) <= 512", name=op.f("ck_portal_sessions_user_agent_length")
        ),
        # Absolute cap despite sliding expiry: 12 h for a client session, 2 h for a preview.
        sa.CheckConstraint(
            "expires_at <= created_at + CASE WHEN created_by_staff IS NULL"
            " THEN interval '12 hours' ELSE interval '2 hours' END",
            name=op.f("ck_portal_sessions_max_lifetime"),
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "request_id", "link_id"],
            ["portal_links.firm_id", "portal_links.request_id", "portal_links.id"],
            name=op.f("fk_portal_sessions_firm_id_portal_links"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "created_by_staff"],
            ["memberships.firm_id", "memberships.user_id"],
            name=op.f("fk_portal_sessions_firm_id_memberships"),
            ondelete="CASCADE",
        ),
        _request_fk("portal_sessions"),
        _firm_fk("portal_sessions"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_portal_sessions")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_portal_sessions_token_hash")),
    )
    op.create_index(
        "ix_portal_sessions_firm_id_request_id_link_id",
        "portal_sessions",
        ["firm_id", "request_id", "link_id"],
        unique=False,
    )
    op.create_index(
        "ix_portal_sessions_firm_id_created_by_staff",
        "portal_sessions",
        ["firm_id", "created_by_staff"],
        unique=False,
        postgresql_where=sa.text("created_by_staff IS NOT NULL"),
    )


def _create_uploads() -> None:
    op.create_table(
        "uploads",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=True),
        sa.Column("uploaded_by_kind", sa.Text(), nullable=False),
        sa.Column("uploaded_by_user", sa.Uuid(), nullable=True),
        sa.Column("link_id", sa.Uuid(), nullable=True),
        sa.Column("object_key", sa.Text(), nullable=False),
        sa.Column("original_filename", sa.Text(), nullable=False),
        sa.Column("declared_content_type", sa.Text(), nullable=False),
        sa.Column("detected_content_type", sa.Text(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("page_count", sa.SmallInteger(), nullable=True),
        sa.Column("status", sa.Text(), server_default="pending_upload", nullable=False),
        sa.Column("scan_result", sa.Text(), nullable=True),
        sa.Column("scanned_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending_upload', 'scanning', 'clean', 'infected', 'rejected_type',"
            " 'abandoned', 'deleted')",
            name=op.f("ck_uploads_status"),
        ),
        sa.CheckConstraint(
            "uploaded_by_kind IN ('client', 'staff', 'seed')",
            name=op.f("ck_uploads_uploaded_by_kind"),
        ),
        sa.CheckConstraint(
            "declared_content_type IN ('application/pdf', 'image/jpeg', 'image/png')",
            name=op.f("ck_uploads_declared_content_type"),
        ),
        sa.CheckConstraint(
            f"object_key = {OBJECT_KEY_SQL}", name=op.f("ck_uploads_object_key_matches_ids")
        ),
        sa.CheckConstraint(
            "size_bytes BETWEEN 1 AND 26214400", name=op.f("ck_uploads_size_bytes_range")
        ),
        sa.CheckConstraint(
            "(uploaded_by_kind = 'staff') = (uploaded_by_user IS NOT NULL)",
            name=op.f("ck_uploads_staff_uploader"),
        ),
        sa.CheckConstraint(
            "status <> 'deleted' OR deleted_at IS NOT NULL", name=op.f("ck_uploads_deleted_at_set")
        ),
        sa.CheckConstraint(
            "length(original_filename) BETWEEN 1 AND 255",
            name=op.f("ck_uploads_original_filename_length"),
        ),
        sa.CheckConstraint(
            "length(detected_content_type) <= 100",
            name=op.f("ck_uploads_detected_content_type_length"),
        ),
        sa.CheckConstraint(
            "length(scan_result) <= 500", name=op.f("ck_uploads_scan_result_length")
        ),
        sa.CheckConstraint("page_count >= 0", name=op.f("ck_uploads_page_count_non_negative")),
        # One-way on purpose: the link FK's SET NULL must never violate it.
        sa.CheckConstraint(
            "uploaded_by_kind = 'client' OR link_id IS NULL",
            name=op.f("ck_uploads_link_client_only"),
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "request_id", "link_id"],
            ["portal_links.firm_id", "portal_links.request_id", "portal_links.id"],
            name=op.f("fk_uploads_firm_id_portal_links"),
            ondelete="SET NULL (link_id)",
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "request_id", "item_id"],
            ["request_items.firm_id", "request_items.request_id", "request_items.id"],
            name=op.f("fk_uploads_firm_id_request_items"),
            ondelete="SET NULL (item_id)",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by_user"], ["users.id"], name=op.f("fk_uploads_uploaded_by_user_users")
        ),
        _request_fk("uploads"),
        _firm_fk("uploads"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_uploads")),
        sa.UniqueConstraint("firm_id", "id", name=op.f("uq_uploads_firm_id_id")),
    )
    op.create_index(
        "ix_uploads_firm_id_request_id_created_at",
        "uploads",
        ["firm_id", "request_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_uploads_firm_id_request_id_item_id",
        "uploads",
        ["firm_id", "request_id", "item_id"],
        unique=False,
        postgresql_where=sa.text("item_id IS NOT NULL"),
    )
    op.create_index(
        "ix_uploads_firm_id_request_id_link_id",
        "uploads",
        ["firm_id", "request_id", "link_id"],
        unique=False,
        postgresql_where=sa.text("link_id IS NOT NULL"),
    )
    op.create_index(
        "ix_uploads_status_created_at",
        "uploads",
        ["status", "created_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('pending_upload', 'scanning')"),
    )
    op.create_index(
        "ix_uploads_uploaded_by_user",
        "uploads",
        ["uploaded_by_user"],
        unique=False,
        postgresql_where=sa.text("uploaded_by_user IS NOT NULL"),
    )


def upgrade() -> None:
    op.create_unique_constraint(
        op.f("uq_request_items_firm_id_request_id_id"),
        "request_items",
        ["firm_id", "request_id", "id"],
    )
    _create_portal_links()
    _create_portal_sessions()
    _create_uploads()
    for table in TABLES:
        enable_rls(table)
    grant_definer_select(*DEFINER_TABLES)
    for function in FUNCTIONS:
        create_definer_function(function)


def downgrade() -> None:
    for function in reversed(FUNCTIONS):
        drop_definer_function(function)
    revoke_definer_select(*DEFINER_TABLES)
    # Policies, grants and indexes go with their tables.
    op.drop_table("uploads")
    op.drop_table("portal_sessions")
    op.drop_table("portal_links")
    op.drop_constraint(
        op.f("uq_request_items_firm_id_request_id_id"), "request_items", type_="unique"
    )
