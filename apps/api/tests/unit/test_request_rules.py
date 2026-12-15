"""Request rules shared by lists and workspaces (owner 2026-12-15)."""

from datetime import date

import pytest

from app.modules.requests.service import is_overdue

TODAY = date(2026, 4, 14)


@pytest.mark.parametrize(
    ("status", "due_date", "overdue"),
    [
        ("sent", date(2026, 4, 13), True),
        ("in_progress", date(2026, 4, 13), True),
        ("sent", TODAY, False),  # due today is not late yet
        ("draft", date(2026, 4, 1), False),  # never sent
        ("complete", date(2026, 4, 1), False),
        ("cancelled", date(2026, 4, 1), False),
    ],
)
def test_only_a_chased_request_past_its_due_date_is_overdue(
    status: str, due_date: date, overdue: bool
) -> None:
    assert is_overdue(status, due_date, TODAY) is overdue
