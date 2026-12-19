"""0012 due_recurrences() takes turns between firms

Revision ID: 3e8b5d21c6f4
Revises: 7c41f0a9d3be
Create Date: 2026-12-19 11:00:00.000000+00:00

A series that cannot be sent (email caps, full plan) stays due. Ordered by age alone, the
blocked series of a few firms could fill every batch of the hourly scan. Now each firm's
oldest series comes first, then each firm's second, and so on. Same arguments, result and
filters as 0005.
"""

from collections.abc import Sequence
from dataclasses import replace

from helpers.functions import DefinerFunction, create_definer_function, drop_definer_function

revision: str = "3e8b5d21c6f4"
down_revision: str | Sequence[str] | None = "7c41f0a9d3be"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# As in 0005. `p_today + 30` is the maximum lead_days (requests.models.MAX_LEAD_DAYS).
OLDEST_FIRST = DefinerFunction(
    name="due_recurrences",
    arguments="p_today date, p_limit integer",
    returns="TABLE (firm_id uuid, series_id uuid)",
    body="""
    SELECT rs.firm_id, rs.id
    FROM request_series AS rs
    JOIN firms AS f ON f.id = rs.firm_id
    WHERE rs.active AND rs.next_period_start - rs.lead_days <= p_today
      AND rs.next_period_start <= p_today + 30
      AND f.deleted_at IS NULL AND (NOT f.is_demo OR f.demo_expires_at > now())
    ORDER BY rs.next_period_start, rs.id
    LIMIT p_limit
    """,
)
FIRMS_TAKE_TURNS = replace(
    OLDEST_FIRST,
    body="""
    SELECT due.firm_id, due.id
    FROM (
        SELECT rs.firm_id, rs.id, rs.next_period_start,
            row_number() OVER (
                PARTITION BY rs.firm_id ORDER BY rs.next_period_start, rs.id
            ) AS turn
        FROM request_series AS rs
        JOIN firms AS f ON f.id = rs.firm_id
        WHERE rs.active AND rs.next_period_start - rs.lead_days <= p_today
          AND rs.next_period_start <= p_today + 30
          AND f.deleted_at IS NULL AND (NOT f.is_demo OR f.demo_expires_at > now())
    ) AS due
    ORDER BY due.turn, due.next_period_start, due.id
    LIMIT p_limit
    """,
)


def upgrade() -> None:
    drop_definer_function(OLDEST_FIRST)
    create_definer_function(FIRMS_TAKE_TURNS)


def downgrade() -> None:
    drop_definer_function(FIRMS_TAKE_TURNS)
    create_definer_function(OLDEST_FIRST)
