"""The periods of a recurring request and how titles name them (FR-REQ-07, D-45). Pure: no
database, no clock.

Periods are counted in months from the first one's start, so a series that starts on the 31st
returns to the 31st after a short month.
"""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta

from app.modules.requests.models import Recurrence

MAX_TITLE = 200  # ck_document_requests_title_length
_MONTHS: dict[str, int] = {"monthly": 1, "quarterly": 3, "annual": 12}
_DAY = timedelta(days=1)


@dataclass(frozen=True)
class Period:
    start: date
    end: date

    @property
    def label(self) -> str:
        """`Mar 2027`, `Jan-Mar 2027`, `Nov 2026-Jan 2027`; with days unless whole months."""
        start, end = self.start, self.end
        day = "" if start.day == 1 and (end + _DAY).day == 1 else "%-d "
        last = f"{end:{day}%b %Y}"
        if not day and (start.year, start.month) == (end.year, end.month):
            return last
        return f"{start:{day}%b}{'' if start.year == end.year else f' {start.year}'}-{last}"


def first_period(start: date, recurrence: Recurrence) -> Period:
    return Period(start, _months_after(start, _MONTHS[recurrence]) - _DAY)


def period_ending_before(anchor: date, recurrence: str, boundary: date) -> Period:
    """The period whose last day is the day before `boundary`, the start of the one after it."""
    months = _months_between(anchor, boundary) - _MONTHS[recurrence]
    return Period(_months_after(anchor, months), boundary - _DAY)


def next_boundary(anchor: date, recurrence: str, boundary: date) -> date:
    return _months_after(anchor, _months_between(anchor, boundary) + _MONTHS[recurrence])


def titled(base: str, period: Period) -> str:
    """`VAT return: Jan-Mar 2027`. The caller checks or cuts the length."""
    return f"{base}: {period.label}"


def retitled(title: str, previous: Period | None, period: Period) -> str:
    """The next request's title: the previous one's with its period replaced (or added, when
    staff reworded the title), cut to fit."""
    base = title.removesuffix(f": {previous.label}") if previous else title
    room = MAX_TITLE - len(titled("", period))
    return titled(base if len(base) <= room else f"{base[: room - 1].rstrip()}…", period)


def _months_between(first: date, second: date) -> int:
    return (second.year - first.year) * 12 + second.month - first.month


def _months_after(anchor: date, months: int) -> date:
    year, month = divmod(anchor.year * 12 + anchor.month - 1 + months, 12)
    month += 1
    return date(year, month, min(anchor.day, monthrange(year, month)[1]))
