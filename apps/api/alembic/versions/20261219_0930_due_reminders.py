"""0011 due_reminder_requests()

Revision ID: 7c41f0a9d3be
Revises: d0e24a963ce2
Create Date: 2026-12-19 09:30:00.000000+00:00

The reminder scan (`reminders.scan_due`, every 5 minutes) finds due requests across firms
through this definer function (ids only). It uses the partial index on `next_reminder_at` from
0005. The definer role already reads `firms` (0001) and `document_requests` (0006).
"""

from collections.abc import Sequence

from helpers.functions import DefinerFunction, create_definer_function, drop_definer_function

revision: str = "7c41f0a9d3be"
down_revision: str | Sequence[str] | None = "d0e24a963ce2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DUE_REMINDER_REQUESTS = DefinerFunction(
    name="due_reminder_requests",
    arguments="p_now timestamptz, p_limit integer",
    returns="TABLE (firm_id uuid, request_id uuid)",
    body="""
    SELECT r.firm_id, r.id
    FROM document_requests AS r
    JOIN firms AS f ON f.id = r.firm_id
    WHERE r.status IN ('sent', 'in_progress')
      AND r.reminders_enabled
      AND r.next_reminder_at <= p_now
      AND f.deleted_at IS NULL
      AND (NOT f.is_demo OR f.demo_expires_at > p_now)
    ORDER BY r.next_reminder_at, r.id
    LIMIT greatest(p_limit, 0)
    """,
)


def upgrade() -> None:
    create_definer_function(DUE_REMINDER_REQUESTS)


def downgrade() -> None:
    drop_definer_function(DUE_REMINDER_REQUESTS)
