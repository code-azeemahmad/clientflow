"""The request status machine (FR-REQ-02), table-driven."""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from app.modules.requests.models import REQUEST_STATUSES, DocumentRequest
from app.modules.requests.status import (
    TRANSITIONS,
    RequestClosedError,
    apply_status,
    can_transition,
    next_status,
)

NOW = datetime(2026, 4, 14, 9, 0, tzinfo=UTC)
REQ, OPT = True, False


@pytest.mark.parametrize(
    ("current", "items", "expected"),
    [
        # sent: waits, starts, or completes
        ("sent", [(REQ, "missing")], "sent"),
        ("sent", [(REQ, "received"), (REQ, "missing")], "in_progress"),
        ("sent", [(REQ, "na_proposed")], "in_progress"),
        ("sent", [(REQ, "rejected")], "in_progress"),
        ("sent", [(REQ, "accepted"), (REQ, "not_applicable")], "complete"),
        # only optional items: every one must be done, or it would close before the client looks
        ("sent", [(OPT, "missing")], "sent"),
        ("sent", [(OPT, "accepted"), (OPT, "not_applicable")], "complete"),
        ("in_progress", [(OPT, "accepted"), (OPT, "received")], "in_progress"),
        ("sent", [], "sent"),
        # in progress: completes only when every required item is done
        ("in_progress", [(REQ, "accepted"), (REQ, "received")], "in_progress"),
        ("in_progress", [(REQ, "accepted"), (OPT, "missing")], "complete"),
        ("in_progress", [(REQ, "accepted"), (OPT, "rejected")], "complete"),
        ("in_progress", [(REQ, "rejected")], "in_progress"),
        ("in_progress", [(REQ, "missing")], "in_progress"),  # never goes back to sent
        # never moved by items
        ("draft", [(REQ, "accepted")], "draft"),
        ("draft", [], "draft"),
        ("complete", [(REQ, "rejected")], "complete"),
        ("cancelled", [(REQ, "accepted")], "cancelled"),
    ],
)
def test_next_status_follows_the_items(
    current: str, items: list[tuple[bool, str]], expected: str
) -> None:
    assert next_status(current, items) == expected


def test_every_status_has_a_transition_entry() -> None:
    assert set(TRANSITIONS) == set(REQUEST_STATUSES)


@pytest.mark.parametrize(
    ("current", "target", "allowed"),
    [
        ("draft", "sent", True),
        ("draft", "cancelled", True),
        ("draft", "in_progress", False),
        ("draft", "complete", False),
        ("sent", "in_progress", True),
        ("sent", "complete", True),
        ("sent", "cancelled", True),
        ("sent", "draft", False),
        ("in_progress", "complete", True),
        ("in_progress", "cancelled", True),
        ("in_progress", "sent", False),
        ("complete", "cancelled", False),
        ("complete", "in_progress", False),
        ("cancelled", "draft", False),
        ("cancelled", "sent", False),
    ],
)
def test_allowed_moves(current: str, target: str, allowed: bool) -> None:
    assert can_transition(current, target) is allowed


def _request(status: str) -> DocumentRequest:
    return DocumentRequest(
        id=uuid4(),
        firm_id=uuid4(),
        client_id=uuid4(),
        title="Q1",
        due_date=date(2026, 4, 30),
        status=status,
        created_by=uuid4(),
        next_reminder_at=NOW,
    )


@pytest.mark.parametrize(
    ("target", "stamped"),
    [("sent", "sent_at"), ("complete", "completed_at")],
)
def test_apply_status_stamps_the_time(target: str, stamped: str) -> None:
    request = _request("sent" if target != "sent" else "draft")

    apply_status(request, target, NOW)

    assert (request.status, getattr(request, stamped)) == (target, NOW)


def test_completing_stops_reminders() -> None:
    request = _request("in_progress")

    apply_status(request, "complete", NOW)

    assert request.next_reminder_at is None


def test_cancelling_must_use_the_single_cancel_path() -> None:
    with pytest.raises(ValueError, match="cancel_requests"):
        apply_status(_request("sent"), "cancelled", NOW)


@pytest.mark.parametrize("closed", ["complete", "cancelled"])
def test_a_closed_request_cannot_move(closed: str) -> None:
    with pytest.raises(RequestClosedError):
        apply_status(_request(closed), "in_progress", NOW)


def test_a_move_the_machine_does_not_allow_is_a_bug() -> None:
    with pytest.raises(ValueError, match="draft -> complete"):
        apply_status(_request("draft"), "complete", NOW)


def test_moving_to_the_current_status_changes_nothing() -> None:
    request = _request("in_progress")

    apply_status(request, "in_progress", NOW)

    assert (request.status, request.next_reminder_at) == ("in_progress", NOW)


# --- staff review moves on items (FR-REQ-03) ----------------------------------------------------

ITEM_STATUSES = ("missing", "received", "accepted", "rejected", "not_applicable", "na_proposed")
ALLOWED = {
    ("received", "accepted"),
    ("received", "rejected"),
    ("accepted", "rejected"),
    ("missing", "not_applicable"),
    ("na_proposed", "not_applicable"),
    ("rejected", "not_applicable"),
    ("na_proposed", "missing"),
    ("not_applicable", "missing"),
}


@pytest.mark.parametrize("current", ITEM_STATUSES)
@pytest.mark.parametrize("target", ["accepted", "rejected", "not_applicable", "missing"])
def test_staff_review_moves(current: str, target: str) -> None:
    from app.modules.requests.status import can_review  # noqa: PLC0415 - test-local

    assert can_review(current, target) is ((current, target) in ALLOWED)


@pytest.mark.parametrize("target", ["received", "na_proposed"])
def test_staff_never_set_client_driven_statuses(target: str) -> None:
    from app.modules.requests.status import can_review  # noqa: PLC0415 - test-local

    assert not any(can_review(current, target) for current in ITEM_STATUSES)
