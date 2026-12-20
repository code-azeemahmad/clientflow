"""What the client reads when the AI check finds a problem (docs/ai-validation.md §2, step 9).
Fixed sentences with our own labels and dates: never a score, a name or the model's words."""

from datetime import date

from app.modules.classification.models import Classification
from app.modules.classification.results import PROBLEMS
from app.seed.catalog import doc_types

_UNREADABLE = (
    "We couldn't read this file clearly. Please upload a sharper photo or the original PDF."
)
_PASSWORD = "This PDF needs a password to open. Please upload a copy without one."  # noqa: S105
_NAME = "We couldn't match the name on this document. Please check it's the right one."
_WRONG = "This may not be the document we asked for. Please check it's the right one."


def client_warning(
    result: Classification | None, period_start: date | None, period_end: date | None
) -> str | None:
    """The first problem found, or None when there is nothing to tell the client."""
    if result is None or result.decision not in PROBLEMS:
        return None
    match result.reason_codes[:1]:
        case ["wrong_type"]:
            return _wrong_type(result)
        case ["wrong_period"]:
            return _wrong_period(result, period_start, period_end)
        case ["name_mismatch"]:
            return _NAME
        case ["password_protected"]:
            return _PASSWORD
    return _UNREADABLE if result.decision == "unreadable" else _WRONG


def _wrong_type(result: Classification) -> str:
    labels = {item.code: item.label for item in doc_types()}
    asked = labels.get(result.expected_doc_type or "")
    if asked is None:  # a type since removed from the list
        return _WRONG
    seen = labels.get(result.doc_type or "")
    if seen is None or result.doc_type == "other":
        return f"This doesn't look like the document we asked for: {asked}."
    return f"This looks like “{seen}”, but we asked for “{asked}”."


def _wrong_period(result: Classification, start: date | None, end: date | None) -> str:
    seen = _period(
        result.period_start or result.period_end, result.period_end or result.period_start
    )
    if start is None or seen is None:
        return _WRONG
    asked = _period(start, end) or f"from {_day(start)}"
    return f"This seems to cover {seen}; we need {asked}."


def _period(start: date | None, end: date | None) -> str | None:
    if start is None or end is None:
        return None
    return _day(start) if start == end else f"{_day(start)} to {_day(end)}"


def _day(day: date) -> str:
    return f"{day.day} {day:%b %Y}"
