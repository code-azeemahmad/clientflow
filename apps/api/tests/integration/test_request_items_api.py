"""Request items API (T3.6, docs/api.md "Requests and items"): real database (app role, RLS)."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Connection, select

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.security import hash_token
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.uploads.models import Upload
from tests.factories import (
    make_client,
    make_firm,
    make_request,
    make_request_item,
    make_staff,
    make_staff_session,
    make_upload,
)
from tests.support import csrf_browser

REQUESTS = "/api/v1/requests"


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    get_settings.cache_clear()
    return create_app()


@pytest.fixture
def firm_id(db: Connection) -> UUID:
    return make_firm()


@pytest.fixture
def staff_id(firm_id: UUID) -> UUID:
    return make_staff(firm_id, "staff")


@pytest.fixture
def staff(app: FastAPI, firm_id: UUID, staff_id: UUID) -> TestClient:
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, staff_id, token_hash=hash_token(token), mfa_verified=True)
    browser = csrf_browser(app)
    browser.cookies.set("cf_session", token)
    return browser


@pytest.fixture
def request_id(firm_id: UUID, staff_id: UUID) -> UUID:
    return make_request(firm_id, make_client(firm_id), staff_id, status="in_progress")


def _items(firm_id: UUID, request_id: UUID) -> list[tuple[int, str, str]]:
    """(position, title, status) in position order."""
    with tenant_session(firm_id) as db:
        rows = db.execute(
            select(RequestItem.position, RequestItem.title, RequestItem.status)
            .where(RequestItem.request_id == request_id)
            .order_by(RequestItem.position)
        ).all()
    return [(row.position, row.title, row.status) for row in rows]


def _request_status(firm_id: UUID, request_id: UUID) -> str | None:
    with tenant_session(firm_id) as db:
        return db.scalar(select(DocumentRequest.status).where(DocumentRequest.id == request_id))


def _three(firm_id: UUID, request_id: UUID) -> list[UUID]:
    return [
        make_request_item(firm_id, request_id, position, title=title)
        for position, title in enumerate(["A", "B", "C"])
    ]


def _patch(staff: TestClient, request_id: UUID, item_id: UUID, body: dict[str, Any]) -> Response:
    return staff.patch(f"{REQUESTS}/{request_id}/items/{item_id}", json=body)


def _errors(response: Response) -> set[tuple[str, str]]:
    assert response.status_code == 422, response.text
    return {(error["field"], error["code"]) for error in response.json()["errors"]}


# --- add --------------------------------------------------------------------------------------


def test_add_appends_a_missing_item(staff: TestClient, firm_id: UUID, request_id: UUID) -> None:
    _three(firm_id, request_id)

    response = staff.post(
        f"{REQUESTS}/{request_id}/items",
        json={"title": "P60", "expected_doc_type": "p60", "required": False},
    )

    assert response.status_code == 201
    added = response.json()["items"][-1]
    assert (added["position"], added["title"], added["status"], added["required"]) == (
        3,
        "P60",
        "missing",
        False,
    )


def test_add_checks_the_doc_type_and_the_item_cap(
    staff: TestClient, firm_id: UUID, request_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.requests import items  # noqa: PLC0415 - test-local

    unknown = staff.post(
        f"{REQUESTS}/{request_id}/items", json={"title": "x", "expected_doc_type": "crystal_ball"}
    )
    monkeypatch.setattr(items, "MAX_ITEMS_PER_TEMPLATE", 1)
    make_request_item(firm_id, request_id, 0)
    full = staff.post(f"{REQUESTS}/{request_id}/items", json={"title": "x"})

    assert _errors(unknown) == {("expected_doc_type", "unknown_doc_type")}
    assert (full.status_code, full.json()["code"]) == (409, "item_limit_reached")


def test_a_required_item_added_to_a_finished_checklist_keeps_it_open(
    staff: TestClient, firm_id: UUID, request_id: UUID
) -> None:
    make_request_item(firm_id, request_id, 0, status="received")

    staff.post(f"{REQUESTS}/{request_id}/items", json={"title": "One more"})
    item = _items(firm_id, request_id)

    assert [status for _, _, status in item] == ["received", "missing"]
    assert _request_status(firm_id, request_id) == "in_progress"


# --- review -----------------------------------------------------------------------------------


def test_accepting_the_last_required_item_completes_the_request(
    staff: TestClient, firm_id: UUID, staff_id: UUID, request_id: UUID
) -> None:
    make_request_item(firm_id, request_id, 0, status="accepted")
    last = make_request_item(firm_id, request_id, 1, status="received")
    make_request_item(firm_id, request_id, 2, status="missing", required=False)

    response = _patch(staff, request_id, last, {"status": "accepted"})

    assert response.status_code == 200
    body = response.json()
    assert (body["request"]["status"], body["request"]["progress"]) == (
        "complete",
        {"done": 2, "total": 3},
    )
    accepted = body["items"][1]
    assert (accepted["reviewed_by"], accepted["status_note"]) == (str(staff_id), None)
    assert accepted["reviewed_at"] is not None


def test_reject_needs_a_note_and_is_audited(
    staff: TestClient, firm_id: UUID, staff_id: UUID, request_id: UUID
) -> None:
    item = make_request_item(firm_id, request_id, 0, status="received")

    no_note = _patch(staff, request_id, item, {"status": "rejected"})
    blank = _patch(staff, request_id, item, {"status": "rejected", "status_note": "  "})
    rejected = _patch(
        staff, request_id, item, {"status": "rejected", "status_note": "Page 2 is missing."}
    )

    assert ("body", "note_required") in _errors(no_note)
    assert ("body", "note_required") in _errors(blank)
    assert rejected.json()["items"][0]["status_note"] == "Page 2 is missing."
    with tenant_session(firm_id) as db:
        event = db.execute(select(AuditEvent)).scalar_one()
    assert (event.action, event.actor_id, event.entity_id) == ("item.rejected", staff_id, item)
    assert event.metadata_ == {"request_id": str(request_id), "from": "received"}


def test_accept_is_audited(staff: TestClient, firm_id: UUID, request_id: UUID) -> None:
    item = make_request_item(firm_id, request_id, 0, status="received")
    make_request_item(firm_id, request_id, 1)

    _patch(staff, request_id, item, {"status": "accepted"})

    with tenant_session(firm_id) as db:
        actions = db.scalars(select(AuditEvent.action)).all()
    assert actions == ["item.accepted"]


@pytest.mark.parametrize(
    "case",
    [
        (
            "missing",
            {"status": "not_applicable", "status_note": "Closed in May."},
            "not_applicable",
        ),
        ("na_proposed", {"status": "not_applicable"}, "not_applicable"),
        ("na_proposed", {"status": "missing"}, "missing"),
        ("not_applicable", {"status": "missing"}, "missing"),
        ("accepted", {"status": "rejected", "status_note": "Wrong year."}, "rejected"),
        ("rejected", {"status": "not_applicable"}, "not_applicable"),
    ],
)
def test_allowed_review_moves(
    staff: TestClient, firm_id: UUID, request_id: UUID, case: tuple[str, dict[str, Any], str]
) -> None:
    current, change, expected = case
    item = make_request_item(firm_id, request_id, 0, status=current)
    make_request_item(firm_id, request_id, 1)  # keeps the request open

    response = _patch(staff, request_id, item, change)

    assert response.status_code == 200
    assert _items(firm_id, request_id)[0][2] == expected


@pytest.mark.parametrize(
    ("current", "target"),
    [
        ("missing", "accepted"),
        ("rejected", "accepted"),
        ("missing", "rejected"),
        ("received", "missing"),
    ],
)
def test_review_moves_the_rules_do_not_allow(
    staff: TestClient, firm_id: UUID, request_id: UUID, current: str, target: str
) -> None:
    item = make_request_item(firm_id, request_id, 0, status=current)
    body: dict[str, Any] = {"status": target}
    if target == "rejected":
        body["status_note"] = "x"

    response = _patch(staff, request_id, item, body)

    assert (response.status_code, response.json()["code"]) == (409, "invalid_item_transition")
    assert _items(firm_id, request_id)[0][2] == current


def test_the_same_status_again_changes_nothing_but_the_note(
    staff: TestClient, firm_id: UUID, request_id: UUID
) -> None:
    item = make_request_item(firm_id, request_id, 0, status="rejected", status_note="Old")

    response = _patch(staff, request_id, item, {"status": "rejected", "status_note": "New"})

    assert response.json()["items"][0]["status_note"] == "New"
    with tenant_session(firm_id) as db:  # not a new review, but the client sees a new note
        assert db.scalars(select(AuditEvent.action)).all() == ["item.note_changed"]


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ({}, ("body", "empty_update")),
        ({"status": None}, ("body", "not_nullable")),
        ({"position": None}, ("body", "not_nullable")),
        ({"status": "received"}, ("status", "literal_error")),
        ({"status": "na_proposed"}, ("status", "literal_error")),
        ({"status": "accepted", "status_note": "x"}, ("body", "note_not_allowed")),
        ({"status_note": "x"}, ("body", "note_not_allowed")),
        ({"position": -1}, ("position", "greater_than_equal")),
        ({"title": "Renamed"}, ("title", "extra_forbidden")),
    ],
)
def test_patch_validates(
    staff: TestClient, firm_id: UUID, request_id: UUID, body: dict[str, Any], error: tuple[str, str]
) -> None:
    item = make_request_item(firm_id, request_id, 0)

    assert error in _errors(_patch(staff, request_id, item, body))


# --- reorder ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "case",
    [(2, 0, "CAB"), (0, 2, "BCA"), (0, 1, "BAC"), (1, 1, "ABC")],
)
def test_moving_an_item_shifts_the_others(
    staff: TestClient, firm_id: UUID, request_id: UUID, case: tuple[int, int, str]
) -> None:
    moved, target, order = case
    ids = _three(firm_id, request_id)

    response = _patch(staff, request_id, ids[moved], {"position": target})

    assert response.status_code == 200
    assert [title for _, title, _ in _items(firm_id, request_id)] == list(order)
    assert [i["title"] for i in response.json()["items"]] == list(order)
    assert [position for position, _, _ in _items(firm_id, request_id)] == [0, 1, 2]


def test_a_position_past_the_end_is_refused(
    staff: TestClient, firm_id: UUID, request_id: UUID
) -> None:
    ids = _three(firm_id, request_id)

    response = _patch(staff, request_id, ids[0], {"position": 3})

    assert _errors(response) == {("position", "position_out_of_range")}


# --- delete -----------------------------------------------------------------------------------


def test_delete_closes_the_gap(staff: TestClient, firm_id: UUID, request_id: UUID) -> None:
    ids = _three(firm_id, request_id)

    response = staff.delete(f"{REQUESTS}/{request_id}/items/{ids[1]}")

    assert response.status_code == 204
    assert _items(firm_id, request_id) == [(0, "A", "missing"), (1, "C", "missing")]


@pytest.mark.parametrize("upload_status", [None, "infected", "deleted"])
def test_an_accepted_item_without_a_clean_file_can_be_deleted(
    staff: TestClient, firm_id: UUID, request_id: UUID, upload_status: str | None
) -> None:
    """FR-REQ-05 guards accepted documents: an accepted item has none without a clean file."""
    accepted = make_request_item(firm_id, request_id, 0, status="accepted")
    make_request_item(firm_id, request_id, 1)
    if upload_status is not None:
        extra = {"deleted_at": datetime.now(UTC)} if upload_status == "deleted" else {}
        upload_id = make_upload(firm_id, request_id, accepted, status=upload_status, **extra)

    response = staff.delete(f"{REQUESTS}/{request_id}/items/{accepted}")

    assert response.status_code == 204
    if upload_status is not None:  # the file stays, without an item (FK SET NULL)
        with tenant_session(firm_id) as db:
            assert db.get(Upload, upload_id).item_id is None  # type: ignore[union-attr]


def test_deleting_the_last_missing_required_item_completes_the_request(
    staff: TestClient, firm_id: UUID, request_id: UUID
) -> None:
    make_request_item(firm_id, request_id, 0, status="accepted")
    missing = make_request_item(firm_id, request_id, 1)

    staff.delete(f"{REQUESTS}/{request_id}/items/{missing}")

    assert _request_status(firm_id, request_id) == "complete"


def test_an_accepted_item_and_the_last_item_cannot_be_deleted(
    staff: TestClient, firm_id: UUID, request_id: UUID
) -> None:
    accepted = make_request_item(firm_id, request_id, 0, status="accepted")
    make_upload(firm_id, request_id, accepted, status="clean")  # the accepted document
    other = make_request_item(firm_id, request_id, 1)

    refused = staff.delete(f"{REQUESTS}/{request_id}/items/{accepted}")
    staff.patch(
        f"{REQUESTS}/{request_id}/items/{accepted}", json={"status": "rejected", "status_note": "x"}
    )
    staff.delete(f"{REQUESTS}/{request_id}/items/{accepted}")
    last = staff.delete(f"{REQUESTS}/{request_id}/items/{other}")

    assert (refused.status_code, refused.json()["code"]) == (409, "item_has_accepted_uploads")
    assert (last.status_code, last.json()["code"]) == (409, "last_item")
    assert _items(firm_id, request_id) == [(0, "Bank statements", "missing")]


# --- closed requests, drafts and tenancy ------------------------------------------------------


CHANGES = [
    ("POST", "", {"title": "x"}),
    ("PATCH", "/{item}", {"position": 0}),
    ("DELETE", "/{item}", None),
]


@pytest.mark.parametrize("closed", ["complete", "cancelled"])
@pytest.mark.parametrize("change", CHANGES)
def test_a_closed_request_cannot_change(
    staff: TestClient,
    firm_id: UUID,
    staff_id: UUID,
    closed: str,
    change: tuple[str, str, dict[str, Any] | None],
) -> None:
    method, suffix, body = change
    request_id = make_request(firm_id, make_client(firm_id), staff_id, status=closed)
    item = make_request_item(firm_id, request_id, 0)
    make_request_item(firm_id, request_id, 1)

    response = staff.request(
        method, f"{REQUESTS}/{request_id}/items{suffix.format(item=item)}", json=body
    )

    assert (response.status_code, response.json()["code"]) == (409, "request_closed")
    assert len(_items(firm_id, request_id)) == 2


def test_a_drafts_checklist_can_be_edited_and_stays_a_draft(
    staff: TestClient, firm_id: UUID, staff_id: UUID
) -> None:
    draft = make_request(firm_id, make_client(firm_id), staff_id)
    item = make_request_item(firm_id, draft, 0)

    staff.patch(f"{REQUESTS}/{draft}/items/{item}", json={"status": "not_applicable"})

    assert _request_status(firm_id, draft) == "draft"


def test_an_item_of_another_request_is_not_found(
    staff: TestClient, firm_id: UUID, staff_id: UUID, request_id: UUID
) -> None:
    other_request = make_request(firm_id, make_client(firm_id), staff_id)
    elsewhere = make_request_item(firm_id, other_request, 0, status="received")

    response = _patch(staff, request_id, elsewhere, {"status": "accepted"})

    assert response.status_code == 404
    assert _items(firm_id, other_request)[0][2] == "received"


@pytest.mark.parametrize(
    ("method", "suffix", "body"),
    [
        ("POST", "", {"title": "x"}),
        ("PATCH", "/{item}", {"status": "accepted"}),
        ("DELETE", "/{item}", None),
    ],
)
def test_another_firms_request_and_items_are_not_found(
    staff: TestClient, method: str, suffix: str, body: dict[str, Any] | None
) -> None:
    other = make_firm()
    foreign = make_request(other, make_client(other), make_staff(other, "owner"), status="sent")
    item = make_request_item(other, foreign, 0, status="received")
    make_request_item(other, foreign, 1)

    response = staff.request(
        method, f"{REQUESTS}/{foreign}/items{suffix.format(item=item)}", json=body
    )

    assert response.status_code == 404
    assert _items(other, foreign) == [
        (0, "Bank statements", "received"),
        (1, "Bank statements", "missing"),
    ]


def test_a_refused_review_also_undoes_a_move_sent_with_it(
    staff: TestClient, firm_id: UUID, request_id: UUID
) -> None:
    ids = _three(firm_id, request_id)

    response = _patch(staff, request_id, ids[2], {"position": 0, "status": "accepted"})

    assert (response.status_code, response.json()["code"]) == (409, "invalid_item_transition")
    assert [title for _, title, _ in _items(firm_id, request_id)] == ["A", "B", "C"]


def test_a_move_and_a_review_in_one_patch(
    staff: TestClient, firm_id: UUID, request_id: UUID
) -> None:
    ids = _three(firm_id, request_id)

    _patch(staff, request_id, ids[2], {"position": 0, "status": "not_applicable"})

    assert _items(firm_id, request_id)[0] == (0, "C", "not_applicable")


def test_a_removed_member_cannot_change_items(firm_id: UUID, request_id: UUID) -> None:
    from app.core.errors import ForbiddenError  # noqa: PLC0415 - test-local
    from app.core.request_context import RequestMeta  # noqa: PLC0415
    from app.modules.auth.sessions import StaffContext  # noqa: PLC0415
    from app.modules.requests import items  # noqa: PLC0415
    from app.modules.requests.schemas import ItemUpdate  # noqa: PLC0415

    item = make_request_item(firm_id, request_id, 0, status="received")
    gone = StaffContext(
        session_id=uuid4(), user_id=uuid4(), firm_id=firm_id, role="staff", mfa_verified=True
    )

    with pytest.raises(ForbiddenError):
        items.update_item(gone, request_id, item, ItemUpdate(status="accepted"), RequestMeta())
    assert _items(firm_id, request_id)[0][2] == "received"


def test_a_note_for_the_client_carries_no_links_and_no_padding(
    staff: TestClient, firm_id: UUID, request_id: UUID
) -> None:
    item = make_request_item(firm_id, request_id, 0, status="received")
    make_request_item(firm_id, request_id, 1)
    phishing = "Failed. Re-verify at pay-hmrc-secure.example now"

    link = _patch(staff, request_id, item, {"status": "rejected", "status_note": phishing})
    padded = _patch(
        staff,
        request_id,
        item,
        {"status": "rejected", "status_note": "Wrong year.\n\n\n\n\nThanks"},
    )

    assert ("status_note", "value_error") in _errors(link)
    assert padded.json()["items"][0]["status_note"] == "Wrong year.\n\nThanks"


@pytest.mark.parametrize(("method", "body"), [("PATCH", {"status": "accepted"}), ("DELETE", None)])
def test_another_firms_item_under_your_own_request_is_not_found(
    staff: TestClient, request_id: UUID, method: str, body: dict[str, Any] | None
) -> None:
    other = make_firm()
    foreign_request = make_request(other, make_client(other), make_staff(other, "owner"))
    foreign_item = make_request_item(other, foreign_request, 0, status="received")
    make_request_item(other, foreign_request, 1)

    response = staff.request(method, f"{REQUESTS}/{request_id}/items/{foreign_item}", json=body)

    assert response.status_code == 404
    assert _items(other, foreign_request)[0] == (0, "Bank statements", "received")


@pytest.mark.parametrize(
    "upload",
    [
        {"status": "scanning"},
        {"status": "pending_upload", "completed_at": datetime.now(UTC)},  # being completed
    ],
)
def test_an_item_is_not_accepted_while_a_file_is_being_checked(
    staff: TestClient, firm_id: UUID, request_id: UUID, upload: dict[str, Any]
) -> None:
    item = make_request_item(firm_id, request_id, 0, status="received")
    make_request_item(firm_id, request_id, 1)
    make_upload(firm_id, request_id, item, status="clean")
    make_upload(firm_id, request_id, item, **upload)

    response = _patch(staff, request_id, item, {"status": "accepted"})

    assert (response.status_code, response.json()["code"]) == (409, "upload_checking")
    assert _items(firm_id, request_id)[0][2] == "received"


@pytest.mark.parametrize("status", ["pending_upload", "clean", "infected", "rejected_type"])
def test_a_file_with_nothing_left_to_check_does_not_block_accept(
    staff: TestClient, firm_id: UUID, request_id: UUID, status: str
) -> None:
    item = make_request_item(firm_id, request_id, 0, status="received")
    other = make_request_item(firm_id, request_id, 1)
    make_upload(firm_id, request_id, item, status=status)  # never completed, or decided
    make_upload(firm_id, request_id, other, status="scanning")  # another item's file

    assert _patch(staff, request_id, item, {"status": "accepted"}).status_code == 200


def test_an_item_can_be_rejected_while_a_file_is_being_checked(
    staff: TestClient, firm_id: UUID, request_id: UUID
) -> None:
    item = make_request_item(firm_id, request_id, 0, status="received")
    make_upload(firm_id, request_id, item, status="scanning")

    response = _patch(staff, request_id, item, {"status": "rejected", "status_note": "Wrong year."})

    assert response.status_code == 200


@pytest.mark.parametrize("current", ["missing", "na_proposed", "rejected"])
def test_an_item_is_not_marked_not_needed_while_a_file_is_being_checked(
    staff: TestClient, firm_id: UUID, request_id: UUID, current: str
) -> None:
    item = make_request_item(firm_id, request_id, 0, status=current, status_note="Note.")
    make_request_item(firm_id, request_id, 1)
    make_upload(firm_id, request_id, item, status="scanning")

    response = _patch(staff, request_id, item, {"status": "not_applicable"})

    assert (response.status_code, response.json()["code"]) == (409, "upload_checking")
    assert _items(firm_id, request_id)[0][2] == current
