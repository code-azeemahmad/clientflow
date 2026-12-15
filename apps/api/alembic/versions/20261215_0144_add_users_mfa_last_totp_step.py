"""0003 users.mfa_last_totp_step: the last TOTP time step accepted, so a code works once

Revision ID: 4ba8565fe9eb
Revises: 1bbc841def8c
Create Date: 2026-12-15 01:44:11.799504+00:00

Nullable with no default, so adding it does not rewrite the table and code that predates it
keeps working.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "4ba8565fe9eb"
down_revision: str | Sequence[str] | None = "1bbc841def8c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("mfa_last_totp_step", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "mfa_last_totp_step")
