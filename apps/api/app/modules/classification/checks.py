"""The decision about an upload, from what the model says it saw (docs/ai-validation.md §2).

Pure functions: no database, no clock. The model only suggests; nothing here accepts an item.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from rapidfuzz import fuzz

from app.integrations.llm.base import ValidatorOutput
from app.modules.classification.models import Decision

ReasonCode = Literal[
    # what the checks found
    "wrong_type",
    "wrong_period",
    "name_mismatch",
    "period_unknown",
    "low_confidence",
    "unreadable",
    "password_protected",
    # why there is no answer to check
    "invalid_output",
    "demo_quota",
    "provider_unavailable",
    "provider_refused",
    "check_failed",
]

# For documents of a week or less, such as a receipt dated just outside the period.
PERIOD_TOLERANCE = timedelta(days=7)
MIN_NAME_SCORE = 0.85
MIN_NAME_WORDS = 2  # "Smith" alone says nothing about which Smith
# Any date on these is an issue, birth or expiry date, not a period the client was asked for.
NO_PERIOD_TYPES = frozenset({"id_document", "proof_of_address", "contract", "other"})
_TITLES = frozenset({"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "sir"})
_WORDS = re.compile(r"[^\W_]+")


@dataclass(frozen=True)
class Expected:
    """What was asked for. `doc_type` is None for a file filed under no item."""

    doc_type: str | None
    period_start: date | None
    period_end: date | None
    names: tuple[str, ...]  # the client's


@dataclass(frozen=True)
class Verdict:
    decision: Decision
    reason_codes: tuple[ReasonCode, ...] = ()
    name_score: float | None = None  # None: there was nothing to compare


def decide(output: ValidatorOutput, expected: Expected, threshold: float) -> Verdict:
    """`threshold` is the firm's minimum confidence for `verified`."""
    score = name_score(_names_on(output), expected.names)
    if not output.is_legible:
        return Verdict("unreadable", ("unreadable",), score)
    in_period = _period_matches(output, expected)
    wrong: list[ReasonCode] = []
    if expected.doc_type not in (None, "other", output.doc_type):
        wrong.append("wrong_type")
    if in_period is False:
        wrong.append("wrong_period")
    if score is not None and score < MIN_NAME_SCORE:
        wrong.append("name_mismatch")
    if wrong:
        return Verdict("mismatch", tuple(wrong), score)
    unsure: list[ReasonCode] = []
    if in_period is None:
        unsure.append("period_unknown")
    if output.confidence < threshold:
        unsure.append("low_confidence")
    return Verdict("needs_review" if unsure else "verified", tuple(unsure), score)


# --- period -------------------------------------------------------------------------------------


def _period_matches(output: ValidatorOutput, expected: Expected) -> bool | None:
    """Whether the document overlaps the requested period. True when no period applies; None when
    the document does not say."""
    if expected.period_start is None or {expected.doc_type, output.doc_type} & NO_PERIOD_TYPES:
        return True
    covered = _covered(output)
    if covered is not None:
        one_date = None in (output.period_start, output.period_end)
        return _overlaps(covered, expected.period_start, expected.period_end, one_date=one_date)
    if output.document_year is not None:
        last_year = (expected.period_end or date.max).year
        return expected.period_start.year <= output.document_year <= last_year or None
    return None


def _overlaps(
    covered: tuple[date, date], first: date, last: date | None, *, one_date: bool
) -> bool | None:
    """Only a short document gets the tolerance: the statement before the one asked for ends the
    day before, so it would always pass. One date alone, just outside, may be that statement's
    last day: nobody can tell."""
    start, end = covered
    days_off = max(start - (last or date.max), first - end)
    if days_off <= timedelta(0):
        return True
    if end - start >= PERIOD_TOLERANCE or days_off > PERIOD_TOLERANCE:
        return False
    return None if one_date else True


def _covered(output: ValidatorOutput) -> tuple[date, date] | None:
    """The document's period; one date alone is a single day, a reversed pair is unknown."""
    start = output.period_start or output.period_end
    end = output.period_end or output.period_start
    if start is None or end is None or start > end:
        return None
    return start, end


# --- names --------------------------------------------------------------------------------------


def _names_on(output: ValidatorOutput) -> list[str]:
    """Who the document may be about. A client's sales invoice is addressed to a customer: there
    the client is the one who issued it."""
    if output.doc_type == "sales_invoice" and output.issuer:
        return [*output.person_names, output.issuer]
    return list(output.person_names)


def name_score(found: Sequence[str], wanted: Sequence[str]) -> float | None:
    """The best match between the names on the document and the client's names, from 0 to 1.
    None when either side has none: many receipts carry no name."""
    scores = [
        _similarity(one, other)
        for one in map(_words, found)
        for other in map(_words, wanted)
        if one and other
    ]
    return max(scores, default=None)


def _words(name: str) -> list[str]:
    """Lowercase words without accents or titles, so "Mr José SMITH" is ["jose", "smith"]."""
    decomposed = unicodedata.normalize("NFKD", name)
    plain = "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()
    return [word for word in _WORDS.findall(plain) if word not in _TITLES]


def _similarity(one: list[str], other: list[str]) -> float:
    if _abbreviates(one, other) or _abbreviates(other, one):
        return 1.0
    return fuzz.ratio(" ".join(sorted(one)), " ".join(sorted(other))) / 100


def _abbreviates(short: list[str], full: list[str]) -> bool:
    """Every word of `short` is a word of `full` or its initial, and one is a whole word:
    "J Smith" and "Jane Smith" for "Jane Elizabeth Smith"."""
    if len(short) < MIN_NAME_WORDS:
        return False
    left = list(full)
    whole_words = 0
    for word in sorted(short, key=len, reverse=True):  # whole words first, then initials
        match = word if word in left else next((w for w in left if _is_initial(word, w)), None)
        if match is None:
            return False
        left.remove(match)
        whole_words += len(word) > 1
    return whole_words > 0


def _is_initial(word: str, full: str) -> bool:
    return len(word) == 1 and full.startswith(word)
