"""When the next reminder is due (FR-REM-01): intervals, due date, working hours, maximum."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from app.modules.reminders.schedule import is_working_time, next_opening, next_reminder_at, next_try
from app.modules.requests.models import DocumentRequest

LONDON = "Europe/London"
MONDAY = datetime(2027, 3, 1, 10, tzinfo=UTC)


def _request(**overrides: Any) -> DocumentRequest:
    values: dict[str, Any] = {
        "sent_at": MONDAY,
        "due_date": date(2027, 3, 15),
        "reminders_enabled": True,
        "reminder_interval_days": 3,
        "overdue_interval_days": 2,
        "send_on_due_date": True,
        "max_reminders": 6,
        "reminder_count": 0,
    }
    return DocumentRequest(**(values | overrides))


def _at(day: int, hour: int = 9, month: int = 3) -> datetime:
    return datetime(2027, month, day, hour, tzinfo=UTC)


@pytest.mark.parametrize(
    ("overrides", "now", "expected"),
    [
        ({}, MONDAY, _at(4)),
        ({"reminder_interval_days": 5}, MONDAY, _at(8)),  # Saturday -> Monday
        ({"reminder_interval_days": 30}, MONDAY, _at(15)),  # the due date comes first
        ({"reminder_interval_days": 30, "send_on_due_date": False}, MONDAY, _at(17)),
        ({"last_reminder_at": _at(15)}, _at(15), _at(17)),  # overdue rhythm
        ({"last_reminder_at": _at(4)}, _at(4), _at(8)),  # Sunday -> Monday
        ({"last_manual_nudge_at": _at(3, 20)}, _at(3, 20), _at(8)),  # Saturday -> Monday
        ({"due_date": date(2027, 3, 1)}, MONDAY, _at(3)),  # sent on the due date
        ({}, _at(10, 12), _at(11)),  # already past: the next morning, not at once
        ({"due_date": date(2027, 3, 28), "last_reminder_at": _at(26)}, _at(26), _at(29, 8)),  # BST
        ({"due_date": date(2027, 3, 6), "reminder_interval_days": 30}, MONDAY, _at(8)),  # Saturday
        (  # due on the Sunday the clocks go back: 09:00 is UTC again on the Monday
            {"due_date": date(2027, 10, 31), "last_reminder_at": _at(29, 8, 10)},
            _at(29, 8, 10),
            _at(1, 9, 11),
        ),
        ({"reminders_enabled": False}, MONDAY, None),
        ({"reminder_count": 6}, MONDAY, None),
        ({"max_reminders": 0}, MONDAY, None),
    ],
)
def test_next_reminder_at(
    overrides: dict[str, Any], now: datetime, expected: datetime | None
) -> None:
    assert next_reminder_at(_request(**overrides), LONDON, now) == expected


def test_the_day_is_the_firms_not_utcs() -> None:
    late = datetime(2027, 3, 1, 23, 30, tzinfo=UTC)  # already Tuesday in Karachi

    reminder = next_reminder_at(_request(sent_at=late), "Asia/Karachi", late)

    assert reminder == datetime(2027, 3, 5, 4, tzinfo=UTC)  # Friday 09:00 there


@pytest.mark.parametrize(
    ("now", "working", "opening"),
    [
        (_at(1, 8), False, _at(1)),
        (_at(1, 9), True, _at(2)),
        (_at(1, 16), True, _at(2)),
        (_at(1, 17), False, _at(2)),
        (_at(5, 18), False, _at(8)),  # Friday evening
        (_at(6, 8), False, _at(8)),  # Saturday morning
    ],
)
def test_working_hours(now: datetime, working: bool, opening: datetime) -> None:
    assert is_working_time(now, LONDON) is working
    assert next_opening(now, LONDON) == opening


@pytest.mark.parametrize(
    ("wait", "expected"),
    [
        (timedelta(seconds=5), _at(2)),  # never today
        (timedelta(hours=23), _at(2)),
        (timedelta(hours=26), _at(2, 11)),  # 09:00 would be refused again
        (timedelta(hours=33), _at(3)),  # room only after closing time
    ],
)
def test_next_try_past_the_email_caps(wait: timedelta, expected: datetime) -> None:
    assert next_try(_at(1), wait, LONDON) == expected
