"""0009 upload object cleanup: uploads.object_deleted_at, undeleted_upload_objects()

Revision ID: 99b20919e65e
Revises: 3e77f322baa5
Create Date: 2026-12-18 05:45:47.193438+00:00

A deleted, infected, rejected or abandoned upload's object is removed right after the row
changes. If that delete fails (storage down), nothing remembered it and the document stayed in
the bucket. `object_deleted_at` records that the objects are confirmed gone; the hourly
`uploads.expire_pending` job deletes and stamps every removed upload without it, found across
firms through this definer function (ids only). Existing removed rows start unstamped, so the
first runs clean them too.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from helpers.functions import DefinerFunction, create_definer_function, drop_definer_function

from alembic import op

revision: str = "99b20919e65e"
down_revision: str | Sequence[str] | None = "3e77f322baa5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_REMOVED = "status IN ('infected', 'rejected_type', 'abandoned', 'deleted')"

# The definer can already SELECT uploads (migration 0006). `completed_at < p_before` too: a
# `/complete` claimed recently may still be copying the object. No firm filter: a deleted
# firm's objects must go as well.
UNDELETED_UPLOAD_OBJECTS = DefinerFunction(
    name="undeleted_upload_objects",
    arguments="p_before timestamptz, p_limit integer",
    returns="TABLE (firm_id uuid, upload_id uuid)",
    body="""
    SELECT u.firm_id, u.id
    FROM uploads AS u
    WHERE u.object_deleted_at IS NULL
      AND u.status IN ('infected', 'rejected_type', 'abandoned', 'deleted')
      AND u.created_at < p_before
      AND (u.completed_at IS NULL OR u.completed_at < p_before)
    ORDER BY u.created_at, u.id
    LIMIT greatest(p_limit, 0)
    """,
)


def upgrade() -> None:
    op.add_column("uploads", sa.Column("object_deleted_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        op.f("ck_uploads_object_deleted_only_when_removed"),
        "uploads",
        f"object_deleted_at IS NULL OR {_REMOVED}",
    )
    op.create_index(
        "ix_uploads_object_cleanup",
        "uploads",
        ["created_at", "id"],
        postgresql_where=sa.text(f"object_deleted_at IS NULL AND {_REMOVED}"),
    )
    create_definer_function(UNDELETED_UPLOAD_OBJECTS)


def downgrade() -> None:
    drop_definer_function(UNDELETED_UPLOAD_OBJECTS)
    op.drop_index("ix_uploads_object_cleanup", table_name="uploads")
    op.drop_constraint(
        op.f("ck_uploads_object_deleted_only_when_removed"), "uploads", type_="check"
    )
    op.drop_column("uploads", "object_deleted_at")
