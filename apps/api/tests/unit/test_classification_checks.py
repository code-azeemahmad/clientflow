"""The decision of the AI check: type, period, name, legibility and confidence combined
(docs/ai-validation.md §2, steps 6 and 7)."""

import io
from datetime import date
from typing import Any

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from pypdf import PdfReader, PdfWriter

from app.integrations.llm.base import ValidatorOutput
from app.modules.classification import documents
from app.modules.classification.checks import Expected, decide, name_score
from app.modules.classification.documents import (
    MAX_PAGES,
    PasswordProtectedError,
    UnreadablePdfError,
    prepare,
)

Q1 = (date(2026, 1, 1), date(2026, 3, 31))
THRESHOLD = 0.8


def _output(**changes: Any) -> ValidatorOutput:
    values: dict[str, Any] = {
        "doc_type": "bank_statement",
        "period_start": Q1[0],
        "period_end": Q1[1],
        "document_year": 2026,
        "person_names": ["Jane Smith"],
        "issuer": "Sample Bank",
        "is_legible": True,
        "confidence": 0.95,
        "reasons": "A bank statement.",
    }
    return ValidatorOutput(**(values | changes))


def _expected(**changes: Any) -> Expected:
    values: dict[str, Any] = {
        "doc_type": "bank_statement",
        "period_start": Q1[0],
        "period_end": Q1[1],
        "names": ("Jane Smith",),
    }
    return Expected(**(values | changes))


WRONG_TYPE = {"doc_type": "payslip"}
WRONG_PERIOD = {"period_start": date(2025, 1, 1), "period_end": date(2025, 3, 31)}
WRONG_NAME = {"person_names": ["Robert Jones"]}


@pytest.mark.parametrize(
    ("changes", "decision", "codes"),
    [
        ({}, "verified", ()),
        (WRONG_TYPE, "mismatch", ("wrong_type",)),
        (WRONG_PERIOD, "mismatch", ("wrong_period",)),
        (WRONG_NAME, "mismatch", ("name_mismatch",)),
        (WRONG_TYPE | WRONG_PERIOD, "mismatch", ("wrong_type", "wrong_period")),
        (
            WRONG_TYPE | WRONG_PERIOD | WRONG_NAME,
            "mismatch",
            ("wrong_type", "wrong_period", "name_mismatch"),
        ),
        # A wrong document stays wrong however unsure the model is, and the reverse.
        (WRONG_TYPE | {"confidence": 0.1}, "mismatch", ("wrong_type",)),
        ({"confidence": 0.8}, "verified", ()),
        ({"confidence": 0.79}, "needs_review", ("low_confidence",)),
        # Nothing else is believed about a page that cannot be read.
        ({"is_legible": False}, "unreadable", ("unreadable",)),
        (WRONG_TYPE | WRONG_NAME | {"is_legible": False}, "unreadable", ("unreadable",)),
        # Many receipts and statements name nobody.
        ({"person_names": []}, "verified", ()),
    ],
)
def test_the_decision(changes: dict[str, Any], decision: str, codes: tuple[str, ...]) -> None:
    verdict = decide(_output(**changes), _expected(), THRESHOLD)

    assert (verdict.decision, verdict.reason_codes) == (decision, codes)


@pytest.mark.parametrize("expected_type", [None, "other"])
def test_any_type_fits_when_none_was_asked_for(expected_type: str | None) -> None:
    verdict = decide(_output(**WRONG_TYPE), _expected(doc_type=expected_type), THRESHOLD)

    assert verdict.decision == "verified"


@pytest.mark.parametrize(
    ("start", "end", "year", "decision", "codes"),
    [
        # A statement must share at least a day with the period: the one before ends the day before.
        (date(2025, 10, 1), date(2025, 12, 31), None, "mismatch", ("wrong_period",)),
        (date(2026, 4, 1), date(2026, 6, 30), None, "mismatch", ("wrong_period",)),
        (date(2025, 12, 2), date(2026, 1, 1), None, "verified", ()),
        (date(2026, 3, 31), date(2026, 4, 30), None, "verified", ()),
        # A week's tolerance on both sides for a document of a week or less, such as a receipt.
        (date(2025, 12, 25), date(2025, 12, 25), None, "verified", ()),
        (date(2025, 12, 24), date(2025, 12, 24), None, "mismatch", ("wrong_period",)),
        (date(2026, 4, 7), date(2026, 4, 7), None, "verified", ()),
        (date(2026, 4, 8), date(2026, 4, 8), None, "mismatch", ("wrong_period",)),
        (date(2026, 4, 1), date(2026, 4, 7), None, "verified", ()),
        (date(2026, 4, 1), date(2026, 4, 8), None, "mismatch", ("wrong_period",)),
        # One date is a document of that day.
        (None, date(2026, 2, 10), None, "verified", ()),
        (date(2024, 2, 10), None, 2026, "mismatch", ("wrong_period",)),
        # Just outside, it may be the last day of the statement before.
        (None, date(2025, 12, 31), None, "needs_review", ("period_unknown",)),
        (date(2026, 4, 1), None, None, "needs_review", ("period_unknown",)),
        (None, date(2025, 12, 24), None, "mismatch", ("wrong_period",)),
        # Without usable dates the year decides, but never against the client.
        (None, None, 2026, "verified", ()),
        (None, None, 2025, "needs_review", ("period_unknown",)),
        (None, None, None, "needs_review", ("period_unknown",)),
        (date(2026, 3, 31), date(2026, 1, 1), None, "needs_review", ("period_unknown",)),
    ],
)
def test_the_period(
    start: date | None, end: date | None, year: int | None, decision: str, codes: tuple[str, ...]
) -> None:
    output = _output(period_start=start, period_end=end, document_year=year)

    verdict = decide(output, _expected(), THRESHOLD)

    assert (verdict.decision, verdict.reason_codes) == (decision, codes)


def test_the_period_is_not_checked_when_it_does_not_apply() -> None:
    no_period = _expected(period_start=None, period_end=None)
    passport = _output(doc_type="id_document", **WRONG_PERIOD)

    assert decide(_output(**WRONG_PERIOD), no_period, THRESHOLD).decision == "verified"
    assert decide(passport, _expected(doc_type="id_document"), THRESHOLD).decision == "verified"


def test_last_tax_years_p60_is_the_wrong_one() -> None:
    last_year = _output(doc_type="p60", period_start=date(2024, 4, 6), period_end=date(2025, 4, 5))
    asked = _expected(doc_type="p60", period_start=date(2025, 4, 6), period_end=date(2026, 4, 5))

    assert decide(last_year, asked, THRESHOLD).reason_codes == ("wrong_period",)


@pytest.mark.parametrize(
    ("doc_type", "issuer", "decision"),
    [
        ("sales_invoice", "Jane Smith", "verified"),  # the client's own, to a customer
        ("sales_invoice", "Robert Jones", "mismatch"),
        ("sales_invoice", None, "mismatch"),
        ("bank_statement", "Jane Smith", "mismatch"),  # only the one it is for counts
    ],
)
def test_a_sales_invoice_may_be_from_the_client(
    doc_type: str, issuer: str | None, decision: str
) -> None:
    output = _output(doc_type=doc_type, issuer=issuer, person_names=["Harbour Lights Cafe"])

    assert decide(output, _expected(doc_type=doc_type), THRESHOLD).decision == decision


@pytest.mark.parametrize(
    ("issuer", "decision"),
    [("Jane Smith", "verified"), ("Robert Jones", "mismatch"), (None, "verified")],
)
def test_a_sales_invoice_that_names_no_customer(issuer: str | None, decision: str) -> None:
    output = _output(doc_type="sales_invoice", issuer=issuer, person_names=[])

    assert decide(output, _expected(doc_type="sales_invoice"), THRESHOLD).decision == decision


def test_an_open_ended_period_has_no_latest_date() -> None:
    later = _output(period_start=date(2027, 5, 1), period_end=date(2027, 5, 31))

    assert decide(later, _expected(period_end=None), THRESHOLD).decision == "verified"


def test_unsure_about_two_things_reports_both() -> None:
    output = _output(period_start=None, period_end=None, document_year=None, confidence=0.3)

    assert decide(output, _expected(), THRESHOLD).reason_codes == (
        "period_unknown",
        "low_confidence",
    )


@pytest.mark.parametrize(
    ("found", "wanted"),
    [
        (["JANE SMITH"], ["Jane Smith"]),
        (["Smith, Jane"], ["Jane Smith"]),
        (["Mrs J Smith"], ["Jane Smith"]),
        (["J. E. Smith"], ["Jane Elizabeth Smith"]),
        (["Jane Elizabeth Smith"], ["Jane Smith"]),
        (["José Núñez"], ["Jose Nunez"]),
        (["Jane Smyth"], ["Jane Smith"]),  # a misread letter
        (["Robert Jones", "Jane Smith"], ["Jane Smith"]),  # a joint account
        (["Smith Trading Ltd"], ["Jane Smith", "Smith Trading Limited"]),  # a secondary name
    ],
)
def test_names_that_match(found: list[str], wanted: list[str]) -> None:
    score = name_score(found, wanted)

    assert score is not None
    assert score >= 0.85


@pytest.mark.parametrize(
    ("found", "wanted"),
    [
        (["Robert Jones"], ["Jane Smith"]),
        (["Smith"], ["Jane Smith"]),  # any Smith
        (["Peter Smith"], ["Jane Smith"]),
        (["P Smith"], ["Jane Smith"]),
        (["J S"], ["Jane Smith"]),  # initials alone
    ],
)
def test_names_that_do_not_match(found: list[str], wanted: list[str]) -> None:
    score = name_score(found, wanted)

    assert score is not None
    assert score < 0.85


@pytest.mark.parametrize(
    ("found", "wanted"), [([], ["Jane Smith"]), (["Mr"], ["Jane Smith"]), (["Jane"], ["---"])]
)
def test_nothing_to_compare_has_no_score(found: list[str], wanted: list[str]) -> None:
    assert name_score(found, wanted) is None


# --- documents.prepare --------------------------------------------------------------------------


def _pdf(pages: int, user_password: str | None = None) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    if user_password is not None:
        writer.encrypt(user_password, owner_password="owner")  # noqa: S106 - a test file
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_a_short_pdf_and_a_photo_go_as_they_are() -> None:
    pdf = _pdf(MAX_PAGES)

    assert prepare(pdf, "application/pdf") is pdf
    assert prepare(b"photo", "image/jpeg") == b"photo"


def _pages(pdf: bytes) -> int:
    return len(PdfReader(io.BytesIO(pdf)).pages)


@pytest.mark.parametrize("password", [None, ""])  # "": encrypted, but it opens without one
def test_a_long_pdf_is_cut_to_its_first_pages(password: str | None) -> None:
    assert _pages(prepare(_pdf(MAX_PAGES + 5, password), "application/pdf")) == MAX_PAGES


@pytest.mark.parametrize("claimed", [b"1 ", b"99"])
def test_the_page_count_the_file_claims_is_not_believed(claimed: bytes) -> None:
    honest = _pdf(MAX_PAGES + 5)
    lying = honest.replace(b"/Count 35", b"/Count " + claimed)
    assert lying != honest

    assert _pages(prepare(lying, "application/pdf")) == MAX_PAGES


def test_a_pdf_that_needs_a_password_is_refused() -> None:
    with pytest.raises(PasswordProtectedError):
        prepare(_pdf(1, "secret"), "application/pdf")


def test_a_short_pdf_that_only_forbids_editing_is_sent() -> None:
    pdf = _pdf(1, "")

    assert prepare(pdf, "application/pdf") is pdf


def test_a_pdf_we_cannot_read_is_not_sent() -> None:
    with pytest.raises(UnreadablePdfError) as caught:
        prepare(b"%PDF-1.7 broken", "application/pdf")
    assert caught.value.__cause__ is None


def test_the_time_limit_is_not_taken_for_a_bad_file(monkeypatch: pytest.MonkeyPatch) -> None:
    def _too_slow(_stream: object) -> None:
        raise SoftTimeLimitExceeded

    monkeypatch.setattr(documents, "PdfReader", _too_slow)

    with pytest.raises(SoftTimeLimitExceeded):
        prepare(b"%PDF-1.7", "application/pdf")
