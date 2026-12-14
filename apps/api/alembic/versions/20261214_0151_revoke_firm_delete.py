"""0002 revoke firm delete: clientflow_app can no longer DELETE firms (decision D-28)

Revision ID: 1bbc841def8c
Revises: 70398c59f78f
Create Date: 2026-12-14 01:51:46.956335+00:00

Deleting a firm cascades to every tenant table, audit_events included (FK cascades run as
the table owner, past the app's missing DELETE on audit_events). Firms are soft-deleted
(`deleted_at`) by the app; hard deletes (demo cleanup, retention) go through a dedicated
maintenance path added with P7.
"""

from collections.abc import Sequence

from helpers.functions import APP_ROLE

from alembic import op

revision: str = "1bbc841def8c"
down_revision: str | Sequence[str] | None = "70398c59f78f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(f"REVOKE DELETE ON firms FROM {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"GRANT DELETE ON firms TO {APP_ROLE}")
