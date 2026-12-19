"""AI check results as clientflow_app (docs/database.md §3.3, D-31): RLS, the composite upload
FK, CHECKs, history and cascades. Schema-wide RLS checks: tests/security/test_rls_enforced.py.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.core.db import system_session, tenant_session
from app.modules.classification.models import DECISIONS, PROVIDERS, Classification
from tests.factories import (
    make_classification,
    make_client,
    make_firm,
    make_request,
    make_staff,
    make_upload,
)

pytestmark = pytest.mark.usefixtures("db")


def _request(firm: UUID) -> UUID:
    return make_request(firm, make_client(firm), created_by=make_staff(firm), status="sent")


def _upload(firm: UUID) -> UUID:
    return make_upload(firm, _request(firm), status="clean")


def _ids(firm: UUID | None) -> set[UUID]:
    with tenant_session(firm) if firm else system_session() as db:
        return set(db.scalars(select(Classification.id)))


# --- RLS --------------------------------------------------------------------------------------


def test_each_firm_sees_only_its_own_results() -> None:
    firm_a, firm_b = make_firm(), make_firm()
    result_a = make_classification(firm_a, _upload(firm_a))
    result_b = make_classification(firm_b, _upload(firm_b))

    assert _ids(firm_a) == {result_a}
    assert _ids(firm_b) == {result_b}
    assert _ids(None) == set()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE classifications SET decision = 'verified' WHERE id = :id",
        "DELETE FROM classifications WHERE id = :id",
    ],
    ids=["update", "delete"],
)
def test_another_firms_results_cannot_be_changed(statement: str) -> None:
    """RLS filters UPDATE/DELETE silently: zero rows, not an error."""
    firm_a, firm_b = make_firm(), make_firm()
    result = make_classification(firm_a, _upload(firm_a), decision="mismatch")

    with tenant_session(firm_b) as db:
        changed = db.execute(text(statement), {"id": result}).rowcount  # type: ignore[attr-defined]

    assert changed == 0
    with tenant_session(firm_a) as db:
        kept = db.scalars(select(Classification).where(Classification.id == result)).one()
        assert kept.decision == "mismatch"


def test_a_result_cannot_be_written_for_another_firm() -> None:
    firm_a, firm_b = make_firm(), make_firm()
    upload_b = _upload(firm_b)

    with pytest.raises(ProgrammingError, match="row-level security"), tenant_session(firm_a) as db:
        db.add(
            Classification(
                firm_id=firm_b,
                upload_id=upload_b,
                provider="fake",
                model="fake-1",
                prompt_version="v1",
                decision="verified",
            )
        )


# --- composite FK (D-31) ------------------------------------------------------------------------


def test_a_result_cannot_point_at_another_firms_upload() -> None:
    """FK checks ignore RLS: only the composite FK stops this link."""
    firm_a, firm_b = make_firm(), make_firm()

    with pytest.raises(IntegrityError, match="fk_classifications_firm_id_uploads"):
        make_classification(firm_a, _upload(firm_b))


# --- CHECK constraints --------------------------------------------------------------------------

BAD_VALUES: list[tuple[str, dict[str, Any], str]] = [
    ("unknown decision", {"decision": "accepted"}, "decision"),
    ("unknown provider", {"provider": "openai"}, "provider"),
    ("empty model", {"model": ""}, "model_length"),
    ("model over 100", {"model": "a" * 101}, "model_length"),
    ("empty prompt version", {"prompt_version": ""}, "prompt_version_length"),
    ("prompt version over 20", {"prompt_version": "a" * 21}, "prompt_version_length"),
    ("expected type over 64", {"expected_doc_type": "a" * 65}, "expected_doc_type_length"),
    ("doc type over 64", {"doc_type": "a" * 65}, "doc_type_length"),
    ("reasons over 500", {"reasons": "a" * 501}, "reasons_length"),
    ("over 10 reason codes", {"reason_codes": ["wrong_type"] * 11}, "reason_codes_count"),
    ("confidence below 0", {"confidence": Decimal("-0.01")}, "confidence_range"),
    ("confidence over 1", {"confidence": Decimal("1.01")}, "confidence_range"),
    ("name score below 0", {"name_match_score": Decimal("-0.01")}, "name_match_score_range"),
    ("name score over 1", {"name_match_score": Decimal("1.01")}, "name_match_score_range"),
    ("year before 2000", {"document_year": 1999}, "document_year_range"),
    ("year after 2100", {"document_year": 2101}, "document_year_range"),
    ("negative input tokens", {"input_tokens": -1}, "input_tokens_non_negative"),
    ("negative output tokens", {"output_tokens": -1}, "output_tokens_non_negative"),
    ("negative cost", {"cost_usd": Decimal("-0.000001")}, "cost_usd_non_negative"),
    ("negative latency", {"latency_ms": -1}, "latency_ms_non_negative"),
]


@pytest.mark.parametrize(
    ("values", "constraint"),
    [(values, constraint) for _, values, constraint in BAD_VALUES],
    ids=[name for name, _, _ in BAD_VALUES],
)
def test_checks_reject_bad_values(values: dict[str, Any], constraint: str) -> None:
    firm = make_firm()
    upload = _upload(firm)

    with pytest.raises(IntegrityError, match=f"ck_classifications_{constraint}"):
        make_classification(firm, upload, **values)


@pytest.mark.parametrize(
    "values",
    [
        {
            "model": "a",
            "prompt_version": "a",
            "confidence": Decimal(0),
            "name_match_score": Decimal(0),
            "document_year": 2000,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": Decimal(0),
            "latency_ms": 0,
        },
        {
            "model": "a" * 100,
            "prompt_version": "a" * 20,
            "expected_doc_type": "a" * 64,
            "doc_type": "a" * 64,
            "reasons": "a" * 500,
            "reason_codes": ["wrong_type"] * 10,
            "confidence": Decimal(1),
            "name_match_score": Decimal(1),
            "document_year": 2100,
        },
    ],
    ids=["lowest", "highest"],
)
def test_checks_accept_their_limits(values: dict[str, Any]) -> None:
    firm = make_firm()

    result = make_classification(firm, _upload(firm), **values)

    assert _ids(firm) == {result}


def test_every_decision_and_provider_is_accepted() -> None:
    firm = make_firm()
    upload = _upload(firm)

    results = {make_classification(firm, upload, decision=value) for value in DECISIONS}
    results |= {make_classification(firm, upload, provider=value) for value in PROVIDERS}

    assert _ids(firm) == results


def test_reversed_periods_are_stored() -> None:
    """The dates come from the model: a wrong pair must not lose the whole result."""
    firm = make_firm()

    result = make_classification(
        firm, _upload(firm), period_start=date(2026, 6, 30), period_end=date(2026, 4, 1)
    )

    assert _ids(firm) == {result}


def test_a_failed_check_needs_no_model_output() -> None:
    firm = make_firm()
    upload = _upload(firm)

    with tenant_session(firm) as db:
        db.add(
            Classification(
                firm_id=firm,
                upload_id=upload,
                provider="gemini",
                model="some-model",
                prompt_version="v1",
                decision="error",
            )
        )

    with tenant_session(firm) as db:
        stored = db.scalars(select(Classification)).one()
        assert stored.reason_codes == []
        assert stored.expected_doc_type is None  # an upload filed under no item
        assert (stored.doc_type, stored.is_legible, stored.confidence) == (None, None, None)
        assert stored.created_at is not None


# --- history and cascades -----------------------------------------------------------------------


def test_every_run_is_kept_and_the_newest_comes_first() -> None:
    firm = make_firm()
    upload = _upload(firm)
    now = datetime.now(UTC)
    # Inserted newest first, so insertion order cannot pass for time order.
    newest = make_classification(firm, upload, created_at=now)
    oldest = make_classification(firm, upload, created_at=now - timedelta(hours=1))

    with tenant_session(firm) as db:
        runs = db.scalars(
            select(Classification.id)
            .where(Classification.firm_id == firm, Classification.upload_id == upload)
            .order_by(Classification.created_at.desc())
        ).all()

    assert runs == [newest, oldest]


@pytest.mark.parametrize("table", ["uploads", "document_requests"])
def test_results_go_with_their_upload_and_request(table: str) -> None:
    """The firm cascade: test_schema_identity.py."""
    firm = make_firm()
    request = _request(firm)
    upload = make_upload(firm, request, status="clean")
    make_classification(firm, upload)
    kept = make_classification(firm, _upload(firm))
    target = {"uploads": upload, "document_requests": request}[table]

    with tenant_session(firm) as db:
        db.execute(text(f"DELETE FROM {table} WHERE id = :id"), {"id": target})  # noqa: S608

    assert _ids(firm) == {kept}
