"""Asking the model about one file and deciding on its answer. No database: the evaluation
(`evals/run_eval.py`) runs this same code, so what it measures is what production does."""

from dataclasses import dataclass

import structlog

from app.integrations.llm.base import (
    DocumentToCheck,
    DocumentValidator,
    InvalidOutputError,
    ValidatorOutput,
    ValidatorRefusedError,
)
from app.modules.classification.checks import Expected, ReasonCode, Verdict, decide
from app.modules.classification.prompt import JSON_REMINDER, system_prompt, user_prompt

log = structlog.get_logger()


@dataclass(frozen=True)
class SentFile:
    """A file as it goes to the model: `data` comes from `documents.prepare`."""

    data: bytes
    content_type: str
    filename: str  # for the fake only


@dataclass(frozen=True)
class Answer:
    """What one check found, ready to store."""

    verdict: Verdict
    output: ValidatorOutput | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None


def no_answer(code: ReasonCode) -> Answer:
    return Answer(Verdict("error", (code,)))


def password_protected() -> Answer:
    return Answer(Verdict("unreadable", ("password_protected",)))


def ask(
    validator: DocumentValidator, file: SentFile, expected: Expected, threshold: float
) -> Answer:
    """One call, and one more if the answer is unusable. Raises `ValidatorUnavailableError` for
    the caller to retry."""
    used_input = used_output = 0
    for rules in (system_prompt(), f"{system_prompt()}\n\n{JSON_REMINDER}"):
        try:
            result = validator.validate(_document(file, expected, rules))
        except InvalidOutputError as exc:
            log.warning("classification_invalid_output", error=str(exc))  # field names only
            used_input += exc.input_tokens
            used_output += exc.output_tokens
            continue
        except ValidatorRefusedError as exc:  # our own text: a status code
            log.error("classification_refused", error=str(exc))
            return no_answer("provider_refused")
        return Answer(
            decide(result.output, expected, threshold),
            result.output,
            used_input + result.input_tokens,
            used_output + result.output_tokens,
            result.latency_ms,
        )
    return Answer(
        Verdict("needs_review", ("invalid_output",)),
        input_tokens=used_input,
        output_tokens=used_output,
    )


def _document(file: SentFile, expected: Expected, rules: str) -> DocumentToCheck:
    doc_type = expected.doc_type or "other"
    return DocumentToCheck(
        data=file.data,
        content_type=file.content_type,
        system_prompt=rules,
        user_prompt=user_prompt(doc_type, expected.period_start, expected.period_end),
        expected_doc_type=doc_type,
        period_start=expected.period_start,
        period_end=expected.period_end,
        filename=file.filename,
    )
