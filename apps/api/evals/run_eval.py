"""Runs the production check on every synthetic file and writes a report (docs/ai-validation.md §6).

    uv run --env-file .env python -m evals.run_eval --provider gemini

Every document is drawn from code as it is sent: no file on disk is read, so a real one can never
go to the free tier (docs/security.md §7). To look at them: `scripts/make_synthetic_docs.py`.

Gemini needs `GEMINI_API_KEY` (and optionally `GEMINI_MODEL`) in the environment; the key is never
printed. Answers are saved as they come, so the same command carries on after a stop: only codes
and numbers are saved, never what the model wrote.

Exit codes: 0 targets met (or a fake run), 1 a target missed, 2 cannot start, 3 stopped early.
"""

import argparse
import hashlib
import json
import os
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import Settings
from app.integrations.llm import base, gemini
from app.integrations.llm.base import (
    DocumentToCheck,
    DocumentValidator,
    ValidatorResult,
    ValidatorUnavailableError,
)
from app.integrations.llm.fake import FakeValidator
from app.integrations.llm.gemini import GeminiValidator
from app.modules.classification import ask as asking
from app.modules.classification import checks, documents, prompt
from app.modules.classification.ask import Answer, SentFile, ask, no_answer, password_protected
from app.modules.classification.checks import Expected
from app.modules.classification.documents import (
    PasswordProtectedError,
    UnreadablePdfError,
    prepare,
)
from app.modules.classification.prompt import PROMPT_VERSION
from evals.cases import Case, all_cases
from evals.dataset import HERE
from evals.metrics import Result, Run, metrics, report
from evals.render import content_type, render

REPORTS = HERE / "reports"
THRESHOLD = 0.90  # what a new firm starts with (firms.ai_confidence_threshold)
CALLS_PER_MINUTE = 10
WAITS_S = (30, 60, 120)  # after a rate limit or an outage
MAX_REFUSALS = 3  # in a row
OK, MISSED, CANNOT_START, STOPPED = 0, 1, 2, 3


class CannotStartError(Exception):
    """Its text is for the person running the script."""


class RefusedError(Exception):
    """The provider refuses us, not one file: a wrong key or model."""


class PacedValidator:
    """Keeps calls apart and waits out rate limits. The waits are not part of the latency: the
    adapter measures its own call."""

    def __init__(
        self,
        inner: DocumentValidator,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.provider, self.model = inner.provider, inner.model
        self._inner, self._sleep, self._clock = inner, sleep, clock
        self._next = 0.0

    def validate(self, document: DocumentToCheck) -> ValidatorResult:
        for wait in WAITS_S:
            try:
                return self._call(document)
            except ValidatorUnavailableError as exc:  # our own text: a status code
                print(f"  {exc}; waiting {wait} s")
                self._sleep(wait)
        return self._call(document)

    def _call(self, document: DocumentToCheck) -> ValidatorResult:
        self._sleep(max(0.0, self._next - self._clock()))
        self._next = self._clock() + 60 / CALLS_PER_MINUTE
        return self._inner.validate(document)


# --- one file -----------------------------------------------------------------------------------


def check(validator: DocumentValidator, case: Case, data: bytes) -> Answer:
    """As the worker does it (`classification/service.py`)."""
    kind = content_type(case.file)
    try:
        ready = prepare(data, kind)
    except PasswordProtectedError:
        return password_protected()
    except UnreadablePdfError:
        return no_answer("check_failed")
    expected = Expected(case.expected_type, *case.period, case.client_names)
    return ask(validator, SentFile(ready, kind, case.file), expected, THRESHOLD)


def to_result(case: Case, answer: Answer) -> Result:
    return Result(
        file=case.file,
        group=case.group,
        true_type=case.doc_type,
        legible=case.legible,
        should=case.decision,
        decision=answer.verdict.decision,
        reasons=answer.verdict.reason_codes,
        doc_type=answer.output.doc_type if answer.output else None,
        input_tokens=answer.input_tokens or 0,
        output_tokens=answer.output_tokens or 0,
        latency_ms=answer.latency_ms,
    )


# --- the whole set ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Progress:
    """Results of an unfinished run, one JSON line each. A changed file, label, model or check
    code gets another key, so an old answer is never mixed into a new report."""

    path: Path
    run_key: bytes

    def key(self, case: Case, data: bytes) -> str:
        parts = (self.run_key, json.dumps(case.label()).encode(), data)
        return hashlib.sha256(b"".join(hashlib.sha256(part).digest() for part in parts)).hexdigest()

    def load(self) -> dict[str, Result]:
        return dict(self._lines())

    def _lines(self) -> Iterator[tuple[str, Result]]:
        if not self.path.exists():
            return
        for line in filter(None, self.path.read_text(encoding="utf-8").splitlines()):
            try:
                saved = json.loads(line)
                values = saved["result"]
                yield saved["key"], Result(**(values | {"reasons": tuple(values["reasons"])}))
            except ValueError, KeyError, TypeError:
                print("  skipping a damaged line in the saved results")  # stopped while writing

    def add(self, key: str, result: Result) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as file:
            # The line break comes first: the line before may have been cut short.
            file.write("\n" + json.dumps({"key": key, "result": asdict(result)}))


def progress_for(validator: DocumentValidator, reports: Path) -> Progress:
    modules = (asking, base, checks, documents, gemini, prompt)
    code = [Path(str(module.__file__)).read_text(encoding="utf-8") for module in modules]
    run = (validator.provider, validator.model, THRESHOLD, base.output_schema(), code)
    return Progress(reports / f"unfinished-{validator.provider}.jsonl", repr(run).encode())


def evaluate(
    validator: DocumentValidator, cases: Sequence[Case], progress: Progress
) -> list[Result]:
    """Raises `ValidatorUnavailableError` or `RefusedError`; what was answered is saved. A refusal
    is not: it costs nothing to ask again."""
    saved = progress.load()
    results: list[Result] = []
    refusals = 0
    for number, case in enumerate(cases, 1):
        data = render(case)
        key = progress.key(case, data)
        result = saved.get(key)
        if result is None:
            result = to_result(case, check(validator, case, data))
            print(f"{number}/{len(cases)} {case.file}: {result.decision}")
            if "provider_refused" in result.reasons:
                refusals += 1
                if refusals == MAX_REFUSALS:
                    raise RefusedError
            else:
                refusals = 0
                progress.add(key, result)
        results.append(result)
    return results


# --- command line -------------------------------------------------------------------------------


def make_validator(provider: str) -> DocumentValidator:
    if provider == "fake":
        return FakeValidator()
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise CannotStartError("GEMINI_API_KEY is not set")
    model = os.environ.get("GEMINI_MODEL") or str(Settings.model_fields["gemini_model"].default)
    return PacedValidator(GeminiValidator(key, model))


def finish(results: Sequence[Result], run: Run, reports: Path) -> int:
    path = reports / f"{run.day}-{run.provider}-{run.prompt_version}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = report(results, run)
    path.write_text(text, encoding="utf-8")
    print(f"\n{text}\nReport: {path}")
    if run.provider == "fake":
        return OK
    return OK if all(metric.passed for metric in metrics(results)) else MISSED


def main(argv: Sequence[str] | None = None, *, reports: Path = REPORTS) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.run_eval")
    parser.add_argument("--provider", choices=("fake", "gemini"), required=True)
    provider = parser.parse_args(argv).provider
    try:
        validator = make_validator(provider)
    except CannotStartError as exc:
        print(exc)
        return CANNOT_START
    print(f"{validator.provider}, model {validator.model}, prompt {PROMPT_VERSION}")
    progress = progress_for(validator, reports)
    try:
        results = evaluate(validator, all_cases(), progress)
    except RefusedError:
        print(
            f"Stopped: the provider refused {MAX_REFUSALS} files in a row. Check the key and the "
            "model name, then run the same command again."
        )
        return STOPPED
    except ValidatorUnavailableError as exc:
        print(f"Stopped: {exc}. Answers so far are saved; run the same command later to go on.")
        return STOPPED
    today = datetime.now(UTC).date().isoformat()
    run = Run(validator.provider, validator.model, PROMPT_VERSION, today, THRESHOLD)
    code = finish(results, run, reports)
    progress.path.unlink(missing_ok=True)  # the next run starts afresh
    return code


if __name__ == "__main__":
    sys.exit(main())
