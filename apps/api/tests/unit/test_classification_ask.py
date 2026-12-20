"""One check of one file: the second try, the tokens and the failures (docs/ai-validation.md §2)."""

from datetime import date

import pytest

from app.integrations.llm.base import (
    DocumentToCheck,
    InvalidOutputError,
    ValidatorOutput,
    ValidatorRefusedError,
    ValidatorResult,
    ValidatorUnavailableError,
)
from app.modules.classification.ask import SentFile, ask
from app.modules.classification.checks import Expected
from app.modules.classification.prompt import JSON_REMINDER

START, END = date(2026, 1, 1), date(2026, 3, 31)
EXPECTED = Expected("bank_statement", START, END, ("Jane Smith",))
UNUSABLE = InvalidOutputError("invalid answer", input_tokens=100, output_tokens=10)
GOOD = ValidatorResult(
    output=ValidatorOutput(
        doc_type="bank_statement",
        period_start=START,
        period_end=END,
        document_year=2026,
        person_names=["Jane Smith"],
        issuer=None,
        is_legible=True,
        confidence=0.95,
        reasons="",
    ),
    model="scripted",
    input_tokens=200,
    output_tokens=20,
    latency_ms=900,
)


class Scripted:
    provider, model = "fake", "scripted"

    def __init__(self, *answers: ValidatorResult | Exception) -> None:
        self._answers = list(answers)
        self.rules: list[str] = []

    def validate(self, document: DocumentToCheck) -> ValidatorResult:
        self.rules.append(document.system_prompt)
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def _ask(validator: Scripted) -> tuple[str, tuple[str, ...], int | None, int | None]:
    answer = ask(validator, SentFile(b"", "application/pdf", "a.pdf"), EXPECTED, 0.9)
    verdict = answer.verdict
    return verdict.decision, verdict.reason_codes, answer.input_tokens, answer.output_tokens


def test_an_unusable_answer_is_asked_for_again_and_both_calls_are_counted() -> None:
    validator = Scripted(UNUSABLE, GOOD)

    assert _ask(validator) == ("verified", (), 300, 30)
    assert [JSON_REMINDER in rules for rules in validator.rules] == [False, True]


def test_two_unusable_answers_leave_it_to_staff() -> None:
    assert _ask(Scripted(UNUSABLE, UNUSABLE)) == ("needs_review", ("invalid_output",), 200, 20)


def test_a_refusal_is_not_tried_again() -> None:
    validator = Scripted(ValidatorRefusedError("400"))

    assert _ask(validator) == ("error", ("provider_refused",), None, None)
    assert len(validator.rules) == 1


def test_an_outage_is_left_to_the_caller() -> None:
    with pytest.raises(ValidatorUnavailableError):
        _ask(Scripted(ValidatorUnavailableError("503")))
