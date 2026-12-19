"""When the next reminder of a request is due (FR-REM-01, D-44). Pure: no database, no clock.

Reminders go out in the morning of a working day in the firm's time zone: `interval_days` after
the last email about the request, on the due date, then every `overdue_interval_days`.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.modules.requests.models import DocumentRequest

OPENS, CLOSES = time(9), time(17)
_SATURDAY = 5


def next_reminder_at(
    request: DocumentRequest, timezone: str, now: datetime, *, since: datetime | None = None
) -> datetime | None:
    """None when reminders are off or used up. Never today: an edited policy that is already
    overdue starts the next working morning, not at once. `since` replaces the last email."""
    if not request.reminders_enabled or request.reminder_count >= request.max_reminders:
        return None
    zone = ZoneInfo(timezone)
    sent = (request.sent_at, request.last_reminder_at, request.last_manual_nudge_at)
    last = (since or max((at for at in sent if at is not None), default=now)).astimezone(zone)
    overdue = timedelta(days=request.overdue_interval_days)
    if last.date() >= request.due_date:
        day = last.date() + overdue
    else:
        around_due = request.due_date if request.send_on_due_date else request.due_date + overdue
        day = min(last.date() + timedelta(days=request.reminder_interval_days), around_due)
    return _morning(max(day, _tomorrow(now, zone)), zone)


def is_working_time(now: datetime, timezone: str) -> bool:
    """Monday to Friday, 09:00 to 17:00 in the firm's time zone."""
    local = now.astimezone(ZoneInfo(timezone))
    return local.weekday() < _SATURDAY and OPENS <= local.time() < CLOSES


def next_opening(now: datetime, timezone: str) -> datetime:
    """The next time working hours start; today's only if it is still ahead."""
    zone = ZoneInfo(timezone)
    local = now.astimezone(zone)
    return _morning(local.date() if local.time() < OPENS else _tomorrow(now, zone), zone)


def working_day(day: date) -> date:
    """`day`, or the Monday after a weekend."""
    while day.weekday() >= _SATURDAY:
        day += timedelta(days=1)
    return day


def next_try(now: datetime, wait: timedelta, timezone: str) -> datetime:
    """The next working morning, or later in working hours if it takes `wait` for the email
    caps to have room: they count the last 24 hours, so 09:00 can be minutes too early."""
    at = max(now + wait, next_opening(now, timezone))
    return at if is_working_time(at, timezone) else next_opening(at, timezone)


def _tomorrow(now: datetime, zone: ZoneInfo) -> date:
    return now.astimezone(zone).date() + timedelta(days=1)


def _morning(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(working_day(day), OPENS, zone).astimezone(UTC)
