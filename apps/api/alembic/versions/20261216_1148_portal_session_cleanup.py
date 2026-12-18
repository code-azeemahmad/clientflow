"""0007 portal session cleanup: ix_portal_sessions_expires_at, expired_portal_sessions()

Revision ID: 9b11de3c40ad
Revises: 7b5374171604
Create Date: 2026-12-16 11:48:50.594079+00:00

Portal sessions (client sessions and staff previews) are deleted once expired by an hourly
job. The job finds them across firms through a definer function (ids only, batched like
`stale_pending_uploads`) and deletes them per firm inside `tenant_session`.
"""

from collections.abc import Sequence

from helpers.functions import DefinerFunction, create_definer_function, drop_definer_function

from alembic import op

revision: str = "9b11de3c40ad"
down_revision: str | Sequence[str] | None = "7b5374171604"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The definer can already SELECT portal_sessions (migration 0006). No firm filter: sessions of
# deleted or expired demo firms are cleaned up too.
EXPIRED_PORTAL_SESSIONS = DefinerFunction(
    name="expired_portal_sessions",
    arguments="p_before timestamptz, p_limit integer",
    returns="TABLE (firm_id uuid, portal_session_id uuid)",
    body="""
    SELECT ps.firm_id, ps.id
    FROM portal_sessions AS ps
    WHERE ps.expires_at < p_before
    ORDER BY ps.expires_at, ps.id
    LIMIT greatest(p_limit, 0)
    """,
)


def upgrade() -> None:
    op.create_index(op.f("ix_portal_sessions_expires_at"), "portal_sessions", ["expires_at", "id"])
    create_definer_function(EXPIRED_PORTAL_SESSIONS)


def downgrade() -> None:
    drop_definer_function(EXPIRED_PORTAL_SESSIONS)
    op.drop_index(op.f("ix_portal_sessions_expires_at"), table_name="portal_sessions")
