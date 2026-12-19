"""Periods of a recurring request and the titles that name them (FR-REQ-07, D-45)."""

from datetime import date

import pytest

from app.modules.recurrence.periods import (
    MAX_TITLE,
    Period,
    first_period,
    next_boundary,
    period_ending_before,
    retitled,
)
from app.modules.requests.models import Recurrence

Q1 = Period(date(2027, 1, 1), date(2027, 3, 31))
Q2 = Period(date(2027, 4, 1), date(2027, 6, 30))


@pytest.mark.parametrize(
    ("start", "recurrence", "end", "label"),
    [
        (date(2027, 3, 1), "monthly", date(2027, 3, 31), "Mar 2027"),
        (date(2027, 1, 1), "quarterly", date(2027, 3, 31), "Jan-Mar 2027"),
        (date(2026, 11, 1), "quarterly", date(2027, 1, 31), "Nov 2026-Jan 2027"),
        (date(2027, 1, 1), "annual", date(2027, 12, 31), "Jan-Dec 2027"),
        (date(2027, 4, 6), "quarterly", date(2027, 7, 5), "6 Apr-5 Jul 2027"),  # UK tax year
        (date(2027, 4, 6), "annual", date(2028, 4, 5), "6 Apr 2027-5 Apr 2028"),
        (date(2028, 2, 1), "monthly", date(2028, 2, 29), "Feb 2028"),
        (date(2027, 1, 31), "monthly", date(2027, 2, 27), "31 Jan-27 Feb 2027"),
    ],
)
def test_first_period(start: date, recurrence: Recurrence, end: date, label: str) -> None:
    period = first_period(start, recurrence)

    assert (period, period.label) == (Period(start, end), label)


@pytest.mark.parametrize(
    ("anchor", "recurrence"),
    [
        (date(2027, 1, 31), "monthly"),
        (date(2027, 11, 30), "quarterly"),
        (date(2028, 2, 29), "annual"),
        (date(2027, 4, 6), "quarterly"),
    ],
)
def test_periods_follow_each_other_without_gaps_or_drift(
    anchor: date, recurrence: Recurrence
) -> None:
    previous = first_period(anchor, recurrence)
    boundary = next_boundary(anchor, recurrence, anchor)
    for _ in range(30):
        assert period_ending_before(anchor, recurrence, boundary) == previous
        following = next_boundary(anchor, recurrence, boundary)
        period = period_ending_before(anchor, recurrence, following)
        assert (period.start - previous.end).days == 1
        boundary, previous = following, period
    # Short months shorten one period only.
    assert date(2028, 12, 31) == _month_start(date(2027, 1, 31), "monthly", 23)


def _month_start(anchor: date, recurrence: str, periods: int) -> date:
    boundary = anchor
    for _ in range(periods):
        boundary = next_boundary(anchor, recurrence, boundary)
    return boundary


@pytest.mark.parametrize(
    ("title", "previous", "expected"),
    [
        ("VAT return: Jan-Mar 2027", Q1, "VAT return: Apr-Jun 2027"),
        ("Quarterly VAT", Q1, "Quarterly VAT: Apr-Jun 2027"),  # reworded by staff
        ("VAT return", None, "VAT return: Apr-Jun 2027"),
    ],
)
def test_the_next_title_names_the_next_period(
    title: str, previous: Period | None, expected: str
) -> None:
    assert retitled(title, previous, Q2) == expected


def test_a_long_title_is_cut_before_the_period() -> None:
    title = retitled("x" * MAX_TITLE, Q1, Q2)

    assert len(title) == MAX_TITLE
    assert title.endswith("…: Apr-Jun 2027")
