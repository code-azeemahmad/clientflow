"""0004 auth_tokens.invited_by: the member who sent an invite

Revision ID: edd90e1f1e78
Revises: 4ba8565fe9eb
Create Date: 2026-12-15 03:51:08.147761+00:00

Nullable with no default, so adding it does not rewrite the table. Invites created before this
revision keep NULL (sender unknown); a deleted sender also leaves NULL (ON DELETE SET NULL).
Only invite tokens may carry a sender. Also indexes pending invites by firm (listing, seats).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "edd90e1f1e78"
down_revision: str | Sequence[str] | None = "4ba8565fe9eb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("auth_tokens", sa.Column("invited_by", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_auth_tokens_invited_by_users"),
        "auth_tokens",
        "users",
        ["invited_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_auth_tokens_invited_by",
        "auth_tokens",
        ["invited_by"],
        postgresql_where=sa.text("invited_by IS NOT NULL"),
    )
    # Pending invites are looked up by firm; until now that scanned every email token.
    op.create_index(
        "ix_auth_tokens_firm_id_created_at",
        "auth_tokens",
        ["firm_id", "created_at"],
        postgresql_where=sa.text("purpose = 'invite' AND used_at IS NULL"),
    )
    op.create_check_constraint(
        op.f("ck_auth_tokens_invited_by_invite_only"),
        "auth_tokens",
        "purpose = 'invite' OR invited_by IS NULL",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_auth_tokens_invited_by_invite_only"), "auth_tokens", type_="check")
    op.drop_index("ix_auth_tokens_firm_id_created_at", table_name="auth_tokens")
    op.drop_index("ix_auth_tokens_invited_by", table_name="auth_tokens")
    op.drop_constraint(op.f("fk_auth_tokens_invited_by_users"), "auth_tokens", type_="foreignkey")
    op.drop_column("auth_tokens", "invited_by")
