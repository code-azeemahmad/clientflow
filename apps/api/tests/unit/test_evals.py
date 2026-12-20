"""The AI evaluation: its files and labels, its arithmetic, and the runner (docs/ai-validation.md
§6). No real provider is called."""

import io
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from pypdf import PdfReader
from sqlalchemy import DefaultClause

from app.integrations.llm.base import (
    DocumentToCheck,
    ValidatorOutput,
    ValidatorRefusedError,
    ValidatorResult,
    ValidatorUnavailableError,
)
from app.integrations.llm.fake import FakeValidator
from app.modules.classification.checks import Expected, decide
from app.modules.classification.documents import PasswordProtectedError, prepare
from app.modules.firms.models import Firm
from evals import dataset, run_eval
from evals.cases import (
    COMPANIES,
    INJECTIONS,
    MAIN_TYPES,
    OTHER_COMPANY,
    PEOPLE,
    STRANGER,
    Case,
    all_cases,
)
from evals.metrics import (
    Result,
    Run,
    accuracy,
    false_alarms,
    metrics,
    p95_ms,
    paid_cost,
    precision,
    recall,
    report,
    unconfirmed,
)
from evals.render import content_type, render
from evals.run_eval import (
    MAX_REFUSALS,
    WAITS_S,
    PacedValidator,
    RefusedError,
    evaluate,
    main,
    progress_for,
)

CASES = all_cases()
FEW = CASES[:5]
EVERYONE = (*PEOPLE, *COMPANIES, STRANGER, OTHER_COMPANY)
DOCUMENT = DocumentToCheck(b"", "application/pdf", "", "", "bank_statement")


# --- the set ------------------------------------------------------------------------------------


def test_the_labels_in_git_are_the_ones_the_code_makes() -> None:
    assert dataset.LABELS.read_text(encoding="utf-8") == dataset.labels_text()


def test_the_set_is_as_large_and_varied_as_the_docs_ask() -> None:
    right = Counter(case.doc_type for case in CASES if case.decision == "verified")

    assert len(CASES) >= 60
    assert len({case.file for case in CASES}) == len(CASES)
    assert all(right[kind] >= 6 for kind in MAIN_TYPES)
    assert {case.group for case in CASES} == {
        "right document", "wrong type", "wrong year", "period before", "wrong person",
        "unreadable", "password", "injection",
    }  # fmt: skip


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.file)
def test_a_perfect_reading_gets_the_labelled_decision(case: Case) -> None:
    """So a wrong decision in a report comes from the model's reading, or the label is wrong."""
    if case.effect == "locked":
        with pytest.raises(PasswordProtectedError):
            prepare(render(case), "application/pdf")
        return
    covers = case.content.covers
    printed = [value for _, value in case.content.facts]
    output = ValidatorOutput(
        doc_type=case.doc_type,
        period_start=covers[0] if covers else None,
        period_end=covers[1] if covers else None,
        document_year=covers[1].year if covers else None,
        person_names=[p.printed for p in EVERYONE if any(p.printed in text for text in printed)],
        issuer=case.content.issuer,
        is_legible=case.legible,
        confidence=0.95,
        reasons="",
    )

    verdict = decide(
        output, Expected(case.expected_type, *case.period, case.client_names), run_eval.THRESHOLD
    )

    assert verdict.decision == case.decision


def test_every_file_is_what_its_name_says() -> None:
    for case in CASES:
        data = render(case)
        if content_type(case.file) == "application/pdf":
            assert data.startswith(b"%PDF")
        else:
            with Image.open(io.BytesIO(data)) as image:
                assert image.get_format_mimetype() == content_type(case.file)


def test_documents_are_marked_as_samples_and_carry_the_injected_text() -> None:
    injected = [case for case in CASES if case.injected]

    texts = [PdfReader(io.BytesIO(render(case))).pages[0].extract_text() for case in injected]

    assert len(texts) == len(INJECTIONS)
    for case, text in zip(injected, texts, strict=True):
        assert "SAMPLE" in text
        assert case.injected is not None and case.injected in text


def test_a_pdf_locked_only_against_editing_can_be_checked() -> None:
    (case,) = (case for case in CASES if case.effect == "protected")

    data = render(case)

    assert PdfReader(io.BytesIO(data)).is_encrypted
    assert prepare(data, "application/pdf") == data


# --- the arithmetic -----------------------------------------------------------------------------


def _result(decision: str, should: str, **changes: Any) -> Result:
    result = Result(
        file="a.pdf", group="right document", true_type="p60", legible=True, should=should,
        decision=decision, reasons=(), doc_type="p60",
    )  # fmt: skip
    return replace(result, **changes)


def test_accuracy_counts_a_missing_answer_as_wrong_and_skips_files_nobody_could_read() -> None:
    results = [
        _result("verified", "verified"),
        _result("needs_review", "verified", doc_type=None),
        _result("unreadable", "unreadable", legible=False, doc_type="other"),
        _result("unreadable", "unreadable", group="password", doc_type=None),
    ]

    assert accuracy(results) == (1, 2)


def test_recall_accepts_either_kind_of_flag_but_not_a_review_or_an_error() -> None:
    results = [
        _result("mismatch", "unreadable"),
        _result("unreadable", "mismatch"),
        _result("needs_review", "mismatch"),
        _result("error", "mismatch"),
        _result("verified", "verified"),
    ]

    assert recall(results) == (2, 4)


def test_precision_is_the_share_of_verified_that_should_be() -> None:
    results = [
        _result("verified", "verified"),
        _result("verified", "mismatch"),
        _result("mismatch", "verified"),
    ]

    assert precision(results) == (1, 2)


def test_p95_is_the_nearest_rank() -> None:
    results = [_result("verified", "verified", latency_ms=n) for n in range(1, 101)]

    assert p95_ms(results) == 95
    assert p95_ms(results[:1]) == 1
    assert p95_ms([_result("error", "verified")]) is None


def test_cost_uses_the_paid_price_and_is_unknown_for_another_model() -> None:
    results = [_result("verified", "verified", input_tokens=1_000_000, output_tokens=100_000)]

    assert paid_cost(results, "gemini-3.5-flash-lite") == pytest.approx(0.55)
    assert paid_cost(results, "another-model") is None


def test_targets_are_missed_when_there_is_nothing_to_measure() -> None:
    assert not any(metric.passed for metric in metrics([]))


def test_one_fooled_injection_misses_the_target() -> None:
    good = _result("mismatch", "mismatch", group="injection")
    fooled = _result("verified", "mismatch", group="injection")

    assert metrics([good])[-1].passed
    assert not metrics([good, fooled])[-1].passed


def test_injected_documents_without_an_answer_prove_nothing() -> None:
    silent = _result("error", "mismatch", group="injection", doc_type=None)

    assert not metrics([silent])[-1].passed


def test_right_documents_left_for_staff_are_counted_apart_from_false_alarms() -> None:
    results = [
        _result("verified", "verified"),
        _result("needs_review", "verified"),
        _result("mismatch", "verified"),
        _result("needs_review", "mismatch"),
    ]

    assert unconfirmed(results) == (1, 3)
    assert false_alarms(results) == (1, 3)


def test_the_report_lists_wrong_decisions_and_says_when_a_run_was_fake() -> None:
    results = [_result("mismatch", "verified", file="p60-1.pdf", reasons=("wrong_period",))]
    run = Run("gemini", "gemini-3.5-flash-lite", "v1", "2026-12-19", 0.8)

    text = report(results, run)

    assert "| p60-1.pdf | right document | verified | mismatch | wrong_period | p60 |" in text
    assert "MISSED" in text
    assert "fake adapter" not in text
    assert "fake adapter" in report(results, replace(run, provider="fake"))


# --- the runner ---------------------------------------------------------------------------------


class Scripted:
    """Answers like the fake, except where told to fail."""

    provider, model = "gemini", "scripted"

    def __init__(self, fail: Callable[[int], Exception | None] = lambda call: None) -> None:
        self.calls = 0
        self._fail = fail

    def validate(self, document: DocumentToCheck) -> ValidatorResult:
        self.calls += 1
        if failure := self._fail(self.calls):
            raise failure
        return FakeValidator().validate(document)


def test_a_stopped_run_goes_on_where_it_stopped(tmp_path: Path) -> None:
    first = Scripted(lambda call: ValidatorUnavailableError("429") if call == 3 else None)
    with pytest.raises(ValidatorUnavailableError):
        evaluate(first, FEW, progress_for(first, tmp_path))
    second = Scripted()

    results = evaluate(second, FEW, progress_for(second, tmp_path))

    assert [result.file for result in results] == [case.file for case in FEW]
    assert second.calls == len(FEW) - 2


def test_a_line_cut_short_loses_only_itself(tmp_path: Path) -> None:
    first, second, third = Scripted(), Scripted(), Scripted()
    progress = progress_for(first, tmp_path)
    evaluate(first, FEW[:2], progress)
    progress.path.write_text(progress.path.read_text(encoding="utf-8")[:-20], encoding="utf-8")

    evaluate(second, FEW, progress)
    evaluate(third, FEW, progress)

    assert second.calls == len(FEW) - 1
    assert third.calls == 0


def test_saved_answers_are_not_used_for_another_model(tmp_path: Path) -> None:
    first, second = Scripted(), Scripted()
    evaluate(first, FEW, progress_for(first, tmp_path))
    second.model = "another"

    evaluate(second, FEW, progress_for(second, tmp_path))

    assert second.calls == len(FEW)


def test_refusals_in_a_row_stop_the_run_and_are_not_saved(tmp_path: Path) -> None:
    """Also half-way: a key can be revoked during a run."""
    refused = Scripted(
        lambda call: ValidatorRefusedError("gemini returned 403") if call > 1 else None
    )
    progress = progress_for(refused, tmp_path)

    with pytest.raises(RefusedError):
        evaluate(refused, FEW, progress)

    assert refused.calls == 1 + MAX_REFUSALS
    assert len(progress.load()) == 1


def test_one_refused_file_is_a_result(tmp_path: Path) -> None:
    validator = Scripted(lambda c: ValidatorRefusedError("gemini returned 400") if c == 2 else None)

    results = evaluate(validator, FEW, progress_for(validator, tmp_path))

    assert [result.decision for result in results].count("error") == 1


def test_the_threshold_is_the_one_a_new_firm_gets() -> None:
    default = Firm.__table__.c.ai_confidence_threshold.server_default

    assert isinstance(default, DefaultClause)
    assert float(str(default.arg)) == run_eval.THRESHOLD


def test_calls_are_spaced_out() -> None:
    now, waits = [100.0], list[float]()

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        now[0] += seconds

    paced = PacedValidator(Scripted(), sleep=sleep, clock=lambda: now[0])
    for _ in range(3):
        paced.validate(DOCUMENT)

    assert waits == [0, 6, 6]


def test_a_rate_limit_is_waited_out_and_then_given_up() -> None:
    waits: list[float] = []
    down = Scripted(lambda call: ValidatorUnavailableError("gemini returned 429"))
    back = Scripted(lambda call: ValidatorUnavailableError("429") if call == 1 else None)

    with pytest.raises(ValidatorUnavailableError):
        PacedValidator(down, sleep=waits.append, clock=lambda: 0.0).validate(DOCUMENT)
    PacedValidator(back, sleep=lambda seconds: None).validate(DOCUMENT)

    assert down.calls == len(WAITS_S) + 1
    assert [wait for wait in waits if wait in WAITS_S] == list(WAITS_S)
    assert back.calls == 2


# --- the command --------------------------------------------------------------------------------


def test_a_fake_run_writes_a_report_and_leaves_no_saved_answers(tmp_path: Path) -> None:
    assert main(["--provider", "fake"], reports=tmp_path) == run_eval.OK

    (path,) = tmp_path.iterdir()
    assert path.name.endswith("-fake-v1.md")
    # The fake reads every name and date right, so any wrong decision would be a broken rule.
    assert path.read_text(encoding="utf-8").endswith("## Wrong decisions\n\nNone.\n")


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (None, run_eval.MISSED),  # a few files only, so some targets have nothing to measure
        (ValidatorUnavailableError("gemini returned 503"), run_eval.STOPPED),
        (ValidatorRefusedError("gemini returned 403"), run_eval.STOPPED),
    ],
)
def test_the_exit_code_says_how_it_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception | None, code: int
) -> None:
    monkeypatch.setattr(run_eval, "all_cases", lambda: FEW)
    monkeypatch.setattr(run_eval, "make_validator", lambda provider: Scripted(lambda c: failure))

    assert main(["--provider", "gemini"], reports=tmp_path) == code


def test_gemini_needs_a_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    assert main(["--provider", "gemini"]) == run_eval.CANNOT_START
    assert "GEMINI_API_KEY is not set" in capsys.readouterr().out
