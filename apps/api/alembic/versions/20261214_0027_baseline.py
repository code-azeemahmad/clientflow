"""baseline: empty root revision; the schema starts in T1.4 (migration 0001)

Revision ID: df00ec90f70e
Revises:
Create Date: 2026-12-14 00:27:34.145575+00:00

Autogenerate output is a draft: review every operation, write RLS, grants and functions
explicitly with helpers.rls / helpers.functions, and keep downgrade() working.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "df00ec90f70e"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The default privileges give clientflow_app DML on every owner table; the migration
    # bookkeeping table must stay out of its reach (a compromised app could repoint the head).
    op.execute("REVOKE ALL ON alembic_version FROM clientflow_app")


def downgrade() -> None:
    # alembic_version survives a downgrade to base; its privileges stay revoked.
    pass
