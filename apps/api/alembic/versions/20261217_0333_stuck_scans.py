"""0008 stuck scans: stuck_scanning_uploads()

Revision ID: 3e77f322baa5
Revises: 9b11de3c40ad
Create Date: 2026-12-17 03:33:25.728806+00:00

An upload is committed as `scanning` before its scan is enqueued, so a broker outage (or a
lost task) leaves it waiting forever: nothing can download it, and the client sees "checking".
The hourly `uploads.expire_pending` job finds those across firms through this definer
function (ids only, batched like `stale_pending_uploads`) and enqueues their scan again.
"""

from collections.abc import Sequence

from helpers.functions import DefinerFunction, create_definer_function, drop_definer_function

revision: str = "3e77f322baa5"
down_revision: str | Sequence[str] | None = "9b11de3c40ad"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The definer can already SELECT uploads (migration 0006). Uploads completed between p_after and
# p_before: older ones are left alone (a file the scanner keeps failing on must not be retried
# forever; it stays `scanning`, so it is never downloadable). `created_at < p_before` lets the
# partial index ix_uploads_status_created_at serve the scan (completed_at >= created_at).
# No firm filter: a deleted firm's upload is still scanned (tenant-scoped, harmless) until
# the firm is purged.
STUCK_SCANNING_UPLOADS = DefinerFunction(
    name="stuck_scanning_uploads",
    arguments="p_after timestamptz, p_before timestamptz, p_limit integer",
    returns="TABLE (firm_id uuid, upload_id uuid)",
    body="""
    SELECT u.firm_id, u.id
    FROM uploads AS u
    WHERE u.status = 'scanning'
      AND u.created_at < p_before
      AND u.completed_at > p_after
      AND u.completed_at < p_before
    ORDER BY u.completed_at, u.id
    LIMIT greatest(p_limit, 0)
    """,
)


def upgrade() -> None:
    create_definer_function(STUCK_SCANNING_UPLOADS)


def downgrade() -> None:
    drop_definer_function(STUCK_SCANNING_UPLOADS)
