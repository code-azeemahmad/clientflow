"""Migration 0005: core-domain tables as clientflow_app (docs/database.md §3.3, D-31).

RLS isolation, composite tenant and membership FKs, uniqueness, CHECKs, ON DELETE behaviour
and `due_recurrences()`. Schema-wide RLS/definer checks: tests/security/test_rls_enforced.py.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.core.db import system_session, tenant_session
from tests.factories import (
    make_client,
    make_firm,
    make_notification,
    make_request,
    make_request_item,
    make_series,
    make_staff,
    make_template,
    make_template_item,
    make_user,
)

pytestmark = pytest.mark.usefixtures("db")

TODAY = date(2026, 3, 29)
CORE_TABLES = (
    "clients",
    "checklist_templates",
    "template_items",
    "request_series",
    "document_requests",
    "request_items",
    "notifications",
)


def _firm_with_rows() -> tuple[UUID, dict[str, UUID]]:
    """A firm with one row in every core-domain table."""
    firm = make_firm()
    user = make_staff(firm)
    client = make_client(firm)
    template = make_template(firm)
    series = make_series(firm, client, template_id=template)
    request = make_request(
        firm, client, created_by=user, series_id=series, period_start=date(2026, 4, 1)
    )
    return firm, {
        "clients": client,
        "checklist_templates": template,
        "template_items": make_template_item(firm, template),
        "request_series": series,
        "document_requests": request,
        "request_items": make_request_item(firm, request),
        "notifications": make_notification(firm, user),
    }


def _ids(firm: UUID | None, table: str) -> set[UUID]:
    session = tenant_session(firm) if firm else system_session()
    with session as db:
        return set(db.execute(text(f"SELECT id FROM {table}")).scalars())  # noqa: S608


# --- RLS --------------------------------------------------------------------------------------


@pytest.mark.parametrize("table", CORE_TABLES)
def test_each_firm_sees_only_its_own_core_rows(table: str) -> None:
    firm_a, rows_a = _firm_with_rows()
    firm_b, rows_b = _firm_with_rows()

    seen_by_a, seen_by_b = _ids(firm_a, table), _ids(firm_b, table)
    seen_without_firm = _ids(None, table)

    assert seen_by_a == {rows_a[table]}
    assert seen_by_b == {rows_b[table]}
    assert seen_without_firm == set()


@pytest.mark.parametrize("statement", ["UPDATE", "DELETE"])
def test_another_firms_rows_cannot_be_changed(statement: str) -> None:
    """RLS filters UPDATE/DELETE silently: zero rows, not an error."""
    firm_a, rows_a = _firm_with_rows()
    firm_b, _ = _firm_with_rows()
    sql = {
        "UPDATE": "UPDATE clients SET display_name = 'Hijacked' WHERE id = :id",
        "DELETE": "DELETE FROM notifications WHERE id = :id",
    }[statement]
    target = rows_a["clients" if statement == "UPDATE" else "notifications"]

    with tenant_session(firm_b) as db:
        changed = db.execute(text(sql), {"id": target}).rowcount  # type: ignore[attr-defined]

    assert changed == 0
    assert target in _ids(firm_a, "clients" if statement == "UPDATE" else "notifications")


def test_a_core_row_cannot_be_written_for_another_firm() -> None:
    firm_a, firm_b = make_firm(), make_firm()

    with pytest.raises(ProgrammingError, match="row-level security"), tenant_session(firm_a) as db:
        db.execute(
            text("INSERT INTO clients (firm_id, display_name, email) VALUES (:f, 'X', 'x@e.com')"),
            {"f": firm_b},
        )


# --- composite tenant and membership FKs (D-31) -------------------------------------------------


def _foreign_parents() -> tuple[UUID, UUID, dict[str, UUID]]:
    """Firm A with a staff user, and firm B's client, template, series, request and member."""
    firm_a, firm_b = make_firm(), make_firm()
    user_a = make_staff(firm_a)
    client_b = make_client(firm_b)
    member_b = make_staff(firm_b)
    parents = {
        "client": client_b,
        "template": make_template(firm_b),
        "series": make_series(firm_b, client_b),
        "request": make_request(firm_b, client_b, created_by=member_b),
        "member": member_b,
    }
    return firm_a, user_a, parents


CrossTenantInsert = Callable[[UUID, UUID, dict[str, UUID]], Any]
CROSS_TENANT_LINKS: list[tuple[str, CrossTenantInsert, str]] = [
    (
        "request -> other firm's client",
        lambda firm, user, p: make_request(firm, p["client"], created_by=user),
        "fk_document_requests_firm_id_clients",
    ),
    (
        "request -> other firm's series",
        lambda firm, user, p: make_request(
            firm,
            make_client(firm),
            created_by=user,
            series_id=p["series"],
            period_start=date(2026, 4, 1),
        ),
        "fk_document_requests_firm_id_request_series",
    ),
    (
        "request assigned to another firm's member",
        lambda firm, user, p: make_request(
            firm, make_client(firm), created_by=user, assigned_user_id=p["member"]
        ),
        "fk_document_requests_firm_id_memberships",
    ),
    (
        "series -> other firm's client",
        lambda firm, user, p: make_series(firm, p["client"]),
        "fk_request_series_firm_id_clients",
    ),
    (
        "series -> other firm's template",
        lambda firm, user, p: make_series(firm, make_client(firm), template_id=p["template"]),
        "fk_request_series_firm_id_checklist_templates",
    ),
    (
        "template item -> other firm's template",
        lambda firm, user, p: make_template_item(firm, p["template"]),
        "fk_template_items_firm_id_checklist_templates",
    ),
    (
        "request item -> other firm's request",
        lambda firm, user, p: make_request_item(firm, p["request"]),
        "fk_request_items_firm_id_document_requests",
    ),
    (
        "notification for another firm's member",
        lambda firm, user, p: make_notification(firm, p["member"]),
        "fk_notifications_firm_id_memberships",
    ),
]


@pytest.mark.parametrize(
    ("insert", "constraint"),
    [(insert, constraint) for _, insert, constraint in CROSS_TENANT_LINKS],
    ids=[name for name, _, _ in CROSS_TENANT_LINKS],
)
def test_rows_cannot_link_to_another_firms_rows(insert: CrossTenantInsert, constraint: str) -> None:
    """FK checks ignore RLS: only the composite FK stops a cross-tenant link."""
    firm_a, user_a, parents = _foreign_parents()

    with pytest.raises(IntegrityError, match=constraint):
        insert(firm_a, user_a, parents)


@pytest.mark.parametrize(
    ("link", "constraint"),
    [
        (
            lambda firm, outsider: _request(firm, assigned_user_id=outsider),
            "fk_document_requests_firm_id_memberships",
        ),
        (
            make_notification,
            "fk_notifications_firm_id_memberships",
        ),
    ],
    ids=["assignee", "notification recipient"],
)
def test_an_account_without_a_membership_cannot_be_assigned_or_notified(
    link: Callable[[UUID, UUID], UUID], constraint: str
) -> None:
    firm = make_firm()
    outsider = make_user()  # an account with no membership anywhere

    with pytest.raises(IntegrityError, match=constraint):
        link(firm, outsider)


def test_removing_a_member_unassigns_requests_and_deletes_their_notifications() -> None:
    firm = make_firm()
    owner, leaver = make_staff(firm), make_staff(firm, role="staff")
    request = make_request(firm, make_client(firm), created_by=leaver, assigned_user_id=leaver)
    make_notification(firm, leaver)
    kept = make_notification(firm, owner)

    with tenant_session(firm) as db:
        db.execute(text("DELETE FROM memberships WHERE user_id = :u"), {"u": leaver})
        assignment = db.execute(
            text(
                "SELECT firm_id, assigned_user_id, created_by FROM document_requests WHERE id = :id"
            ),
            {"id": request},
        ).one()

    assert tuple(assignment) == (firm, None, leaver)  # created_by is history: kept
    assert _ids(firm, "notifications") == {kept}


# --- clients ----------------------------------------------------------------------------------


def test_a_live_client_email_cannot_repeat_in_a_firm_whatever_its_case() -> None:
    firm = make_firm()
    email = f"sam.{uuid4().hex[:8]}@example.com"
    make_client(firm, email=email)

    with pytest.raises(IntegrityError, match="uq_clients_firm_email"):
        make_client(firm, email=email.upper())


def test_a_client_email_is_free_in_another_firm_and_after_archiving() -> None:
    firm, other_firm = make_firm(), make_firm()
    email = f"sam.{uuid4().hex[:8]}@example.com"
    archived = make_client(firm, email=email, archived_at=datetime.now(UTC))

    live = make_client(firm, email=email)
    elsewhere = make_client(other_firm, email=email)

    assert {archived, live} == _ids(firm, "clients")
    assert _ids(other_firm, "clients") == {elsewhere}


def test_client_names_are_searchable_by_trigram_similarity() -> None:
    firm = make_firm()
    wanted = make_client(firm, display_name="Margaret Thornton")
    make_client(firm, display_name="Oliver Bennett")

    with tenant_session(firm) as db:
        found = db.execute(
            text("SELECT id FROM clients WHERE display_name % :q"), {"q": "Margret Thorntn"}
        ).scalars()
        found_ids = list(found)

    assert found_ids == [wanted]


def test_a_client_with_requests_cannot_be_deleted() -> None:
    """Clients are archived, not deleted: their requests keep the history."""
    firm = make_firm()
    client = make_client(firm)
    make_request(firm, client, created_by=make_staff(firm))

    with (
        pytest.raises(IntegrityError, match="fk_document_requests_firm_id_clients"),
        tenant_session(firm) as db,
    ):
        db.execute(text("DELETE FROM clients WHERE id = :id"), {"id": client})


# --- templates --------------------------------------------------------------------------------


def test_a_template_name_is_unique_per_firm() -> None:
    firm, other_firm = make_firm(), make_firm()
    make_template(firm, name="UK year-end")
    make_template(other_firm, name="UK year-end")  # another firm may use the same name

    with pytest.raises(IntegrityError, match="uq_checklist_templates_firm_id_name"):
        make_template(firm, name="UK year-end")


# --- CHECK constraints ----------------------------------------------------------------------------


def _template_item(firm: UUID, **values: Any) -> UUID:
    return make_template_item(firm, make_template(firm), **values)


def _series(firm: UUID, **values: Any) -> UUID:
    return make_series(firm, make_client(firm), **values)


def _request(firm: UUID, **values: Any) -> UUID:
    return make_request(firm, make_client(firm), created_by=make_staff(firm), **values)


def _request_item(firm: UUID, **values: Any) -> UUID:
    return make_request_item(firm, _request(firm), **values)


def _notification(firm: UUID, **values: Any) -> UUID:
    return make_notification(firm, make_staff(firm), **values)


TOO_LONG = "x" * 1001
CHECK_VIOLATIONS: list[tuple[Callable[..., UUID], dict[str, Any], str]] = [
    (make_client, {"display_name": ""}, "ck_clients_display_name_length"),
    (make_client, {"display_name": "x" * 201}, "ck_clients_display_name_length"),
    (make_client, {"notes": "x" * 2001}, "ck_clients_notes_length"),
    (make_client, {"email_status": "spam"}, "ck_clients_email_status"),
    (make_client, {"email": "x" * 309 + "@example.com"}, "ck_clients_email_length"),
    (make_client, {"phone": "1" * 41}, "ck_clients_phone_length"),
    (make_client, {"external_ref": "x" * 101}, "ck_clients_external_ref_length"),
    (make_client, {"secondary_names": ["a"] * 11}, "ck_clients_secondary_names_count"),
    (make_template, {"name": ""}, "ck_checklist_templates_name_length"),
    (make_template, {"name": "x" * 121}, "ck_checklist_templates_name_length"),
    (make_template, {"description": TOO_LONG}, "ck_checklist_templates_description_length"),
    (make_template, {"default_recurrence": "weekly"}, "ck_checklist_templates_default_recurrence"),
    (_template_item, {"title": ""}, "ck_template_items_title_length"),
    (_template_item, {"title": "x" * 201}, "ck_template_items_title_length"),
    (_template_item, {"help_text": TOO_LONG}, "ck_template_items_help_text_length"),
    (_template_item, {"position": -1}, "ck_template_items_position_non_negative"),
    (_template_item, {"expected_doc_type": "x" * 65}, "ck_template_items_expected_doc_type_length"),
    (_series, {"recurrence": "weekly"}, "ck_request_series_recurrence"),
    (_series, {"due_offset_days": 0}, "ck_request_series_due_offset_days_range"),
    (_series, {"due_offset_days": 91}, "ck_request_series_due_offset_days_range"),
    (_series, {"lead_days": -1}, "ck_request_series_lead_days_range"),
    (_series, {"lead_days": 31}, "ck_request_series_lead_days_range"),
    (_request, {"title": ""}, "ck_document_requests_title_length"),
    (_request, {"status": "archived"}, "ck_document_requests_status"),
    (_request, {"reminder_interval_days": 0}, "ck_document_requests_reminder_interval_days_range"),
    (_request, {"reminder_interval_days": 31}, "ck_document_requests_reminder_interval_days_range"),
    (_request, {"overdue_interval_days": 0}, "ck_document_requests_overdue_interval_days_range"),
    (_request, {"overdue_interval_days": 31}, "ck_document_requests_overdue_interval_days_range"),
    (_request, {"max_reminders": -1}, "ck_document_requests_max_reminders_range"),
    (_request, {"max_reminders": 21}, "ck_document_requests_max_reminders_range"),
    (_request, {"reminder_count": -1}, "ck_document_requests_reminder_count_non_negative"),
    (
        _request,
        {"period_start": date(2026, 4, 1), "period_end": date(2026, 3, 31)},
        "ck_document_requests_period_order",
    ),
    (_request, {"period_end": date(2026, 3, 31)}, "ck_document_requests_period_order"),
    (_request_item, {"status": "approved"}, "ck_request_items_status"),
    (_request_item, {"title": ""}, "ck_request_items_title_length"),
    (_request_item, {"title": "x" * 201}, "ck_request_items_title_length"),
    (_request_item, {"help_text": TOO_LONG}, "ck_request_items_help_text_length"),
    (_request_item, {"status_note": TOO_LONG}, "ck_request_items_status_note_length"),
    (_request_item, {"position": -1}, "ck_request_items_position_non_negative"),
    (_request_item, {"expected_doc_type": "x" * 65}, "ck_request_items_expected_doc_type_length"),
    (_notification, {"kind": ""}, "ck_notifications_kind_length"),
    (_notification, {"kind": "x" * 65}, "ck_notifications_kind_length"),
    (_notification, {"title": "x" * 201}, "ck_notifications_title_length"),
    (_notification, {"link_path": "/" + "a" * 500}, "ck_notifications_link_path_length"),
    (_notification, {"payload": {"blob": "x" * 4096}}, "ck_notifications_payload_size"),
]


@pytest.mark.parametrize(
    ("make", "values", "constraint"),
    CHECK_VIOLATIONS,
    ids=[f"{constraint}-{i}" for i, (_, _, constraint) in enumerate(CHECK_VIOLATIONS)],
)
def test_core_check_constraints_reject_bad_values(
    make: Callable[..., UUID], values: dict[str, Any], constraint: str
) -> None:
    firm = make_firm()

    with pytest.raises(IntegrityError, match=constraint):
        make(firm, **values)


BOUNDARY_VALUES: list[tuple[Callable[..., UUID], dict[str, Any]]] = [
    (
        make_client,
        {
            "display_name": "x" * 200,
            "notes": "x" * 2000,
            "email": "x" * 308 + "@example.com",
            "phone": "1" * 40,
            "external_ref": "x" * 100,
            "secondary_names": ["a"] * 10,
        },
    ),
    (make_template, {"name": "x" * 120, "description": "x" * 1000}),
    (_template_item, {"title": "x" * 200, "help_text": "x" * 1000, "expected_doc_type": "x" * 64}),
    (_series, {"due_offset_days": 90, "lead_days": 30}),
    (_series, {"due_offset_days": 1, "lead_days": 0}),
    (
        _request,
        {
            "title": "x" * 200,
            "reminder_interval_days": 30,
            "overdue_interval_days": 30,
            "max_reminders": 20,
            "period_start": date(2026, 4, 1),
            "period_end": date(2026, 4, 1),
        },
    ),
    (_request, {"reminder_interval_days": 1, "overdue_interval_days": 1, "max_reminders": 0}),
    (_request_item, {"title": "x" * 200, "help_text": "x" * 1000, "status_note": "x" * 1000}),
    (_notification, {"kind": "x" * 64, "title": "x" * 200, "link_path": "/" + "a" * 499}),
]


@pytest.mark.parametrize(("make", "values"), BOUNDARY_VALUES)
def test_core_check_constraints_accept_their_limits(
    make: Callable[..., UUID], values: dict[str, Any]
) -> None:
    firm = make_firm()

    row = make(firm, **values)

    assert isinstance(row, UUID)


# --- notifications.link_path (in-app paths only) -----------------------------------------------


@pytest.mark.parametrize(
    "link_path",
    ["/requests/123", "/requests/123/", "/clients?tab=requests&page=2", "/settings/members"],
)
def test_a_notification_may_link_to_an_app_path(link_path: str) -> None:
    firm = make_firm()

    notification = _notification(firm, link_path=link_path)

    assert _ids(firm, "notifications") == {notification}


@pytest.mark.parametrize(
    "link_path",
    [
        "https://evil.example/",
        "//evil.example/",
        "/\\evil.example/",
        "/\t/evil.example",
        "/\n/evil.example",
        "/\r\\evil.example",
        "/ /evil",
        "/.//evil.example",
        "/../admin",
        "/%2F%2Fevil.example",
        "/%5Cevil.example",
        "/javascript:alert(1)",
        "/",
        "requests/123",
    ],
)
def test_a_notification_cannot_link_off_site(link_path: str) -> None:
    """Browsers drop tabs/newlines and read `\\` as `/`, so only a strict allow-list is safe."""
    firm = make_firm()

    with pytest.raises(IntegrityError, match="ck_notifications_link_path_in_app"):
        _notification(firm, link_path=link_path)


# --- positions (DEFERRABLE INITIALLY DEFERRED) -------------------------------------------------
# The `db` fixture never really commits, so deferred checks run at SET CONSTRAINTS ALL IMMEDIATE.


def _positions(firm: UUID, template: UUID) -> dict[UUID, int]:
    with tenant_session(firm) as db:
        rows = db.execute(
            text("SELECT id, position FROM template_items WHERE template_id = :t"), {"t": template}
        ).all()
    return {row.id: row.position for row in rows}


def test_item_positions_can_be_swapped_inside_one_transaction() -> None:
    firm = make_firm()
    template = make_template(firm)
    first = make_template_item(firm, template, position=0)
    second = make_template_item(firm, template, position=1)

    with tenant_session(firm) as db:
        db.execute(text("UPDATE template_items SET position = 1 WHERE id = :id"), {"id": first})
        db.execute(text("UPDATE template_items SET position = 0 WHERE id = :id"), {"id": second})
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))  # raises if the swap collided

    assert _positions(firm, template) == {first: 1, second: 0}


def _template_with_two_items(firm: UUID) -> UUID:
    template = make_template(firm)
    make_template_item(firm, template, position=0)
    make_template_item(firm, template, position=1)
    return template


def _request_with_two_items(firm: UUID) -> UUID:
    request = _request(firm)
    make_request_item(firm, request, position=0)
    make_request_item(firm, request, position=1)
    return request


@pytest.mark.parametrize(
    ("make_parent", "table", "parent_column", "constraint"),
    [
        (
            _template_with_two_items,
            "template_items",
            "template_id",
            "uq_template_items_template_id_position",
        ),
        (
            _request_with_two_items,
            "request_items",
            "request_id",
            "uq_request_items_request_id_position",
        ),
    ],
)
def test_two_items_cannot_keep_the_same_position(
    make_parent: Callable[[UUID], UUID], table: str, parent_column: str, constraint: str
) -> None:
    firm = make_firm()
    parent = make_parent(firm)

    with pytest.raises(IntegrityError, match=constraint), tenant_session(firm) as db:
        db.execute(
            text(f"UPDATE {table} SET position = 0 WHERE {parent_column} = :p"),  # noqa: S608
            {"p": parent},
        )
        db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))


# --- series ----------------------------------------------------------------------------------


def test_a_series_has_one_request_per_period() -> None:
    firm = make_firm()
    client, user = make_client(firm), make_staff(firm)
    period = {"series_id": make_series(firm, client), "period_start": date(2026, 4, 1)}
    make_request(firm, client, created_by=user, **period)

    with pytest.raises(IntegrityError, match="uq_document_requests_firm_id_series_id_period_start"):
        make_request(firm, client, created_by=user, **period)


def test_a_series_request_must_have_a_period() -> None:
    """NULLs are distinct in a unique key: without this CHECK, NULL periods could repeat."""
    firm = make_firm()
    client = make_client(firm)

    with pytest.raises(IntegrityError, match="ck_document_requests_series_period_required"):
        make_request(firm, client, created_by=make_staff(firm), series_id=make_series(firm, client))


def test_deleting_a_series_keeps_its_requests() -> None:
    """ON DELETE SET NULL (series_id) clears only the id; firm_id (NOT NULL) stays."""
    firm = make_firm()
    client = make_client(firm)
    series = make_series(firm, client)
    request = _request(firm, series_id=series, period_start=date(2026, 4, 1))

    with tenant_session(firm) as db:
        db.execute(text("DELETE FROM request_series WHERE id = :id"), {"id": series})
        row = db.execute(
            text("SELECT firm_id, series_id FROM document_requests WHERE id = :id"),
            {"id": request},
        ).one()

    assert tuple(row) == (firm, None)


def test_deleting_a_template_keeps_the_series_that_used_it() -> None:
    firm = make_firm()
    template = make_template(firm)
    series = make_series(firm, make_client(firm), template_id=template)

    with tenant_session(firm) as db:
        db.execute(text("DELETE FROM checklist_templates WHERE id = :id"), {"id": template})
        row = db.execute(
            text("SELECT firm_id, template_id FROM request_series WHERE id = :id"), {"id": series}
        ).one()

    assert tuple(row) == (firm, None)


def test_deleting_a_template_deletes_its_items() -> None:
    firm = make_firm()
    template = make_template(firm)
    make_template_item(firm, template)

    with tenant_session(firm) as db:
        db.execute(text("DELETE FROM checklist_templates WHERE id = :id"), {"id": template})

    assert _positions(firm, template) == {}


# --- due_recurrences(p_today, p_limit) ----------------------------------------------------------

NO_LIMIT = 100_000


def _due(today: date, limit: int = NO_LIMIT) -> list[tuple[UUID, UUID]]:
    with system_session() as db:
        rows = db.execute(
            text("SELECT * FROM due_recurrences(:d, :n)"), {"d": today, "n": limit}
        ).all()
    return [(row.firm_id, row.series_id) for row in rows]


def _series_starting(firm: UUID, start: date, **values: Any) -> UUID:
    return make_series(firm, make_client(firm), next_period_start=start, **values)


def test_due_recurrences_returns_series_within_their_lead_days() -> None:
    firm = make_firm()
    due_today = _series_starting(firm, TODAY + timedelta(days=3), lead_days=3)
    overdue = _series_starting(firm, TODAY - timedelta(days=10), lead_days=0)
    max_lead = _series_starting(firm, TODAY + timedelta(days=30), lead_days=30)
    _series_starting(firm, TODAY + timedelta(days=4), lead_days=3)  # not yet
    _series_starting(firm, TODAY, active=False)

    due = {series for firm_id, series in _due(TODAY) if firm_id == firm}

    assert due == {due_today, overdue, max_lead}


def test_due_recurrences_returns_only_live_firms() -> None:
    live = make_firm()
    live_demo = make_firm(is_demo=True, demo_expires_at=datetime.now(UTC) + timedelta(days=1))
    expired_demo = make_firm(is_demo=True, demo_expires_at=datetime(2020, 1, 1, tzinfo=UTC))
    deleted = make_firm()
    series = {firm: _series_starting(firm, TODAY) for firm in (live, live_demo, expired_demo)}
    _series_starting(deleted, TODAY)
    with tenant_session(deleted) as db:
        db.execute(text("UPDATE firms SET deleted_at = now() WHERE id = :f"), {"f": deleted})

    due = set(_due(TODAY))
    firms_due = {firm_id for firm_id, _ in due}

    assert {(live, series[live]), (live_demo, series[live_demo])} <= due
    assert expired_demo not in firms_due
    assert deleted not in firms_due


def test_due_recurrences_returns_at_most_the_limit_oldest_first() -> None:
    firm = make_firm()
    oldest = _series_starting(firm, date(1991, 1, 1))
    second = _series_starting(firm, date(1991, 2, 1))
    _series_starting(firm, date(1991, 3, 1))

    batch = _due(TODAY, limit=2)

    assert batch == [(firm, oldest), (firm, second)]


def test_due_recurrences_takes_turns_between_firms() -> None:
    busy, quiet = make_firm(), make_firm()
    first = _series_starting(busy, date(1991, 1, 1))
    second = _series_starting(busy, date(1991, 2, 1))
    other = _series_starting(quiet, date(1991, 3, 1))

    assert _due(TODAY, limit=3) == [(busy, first), (quiet, other), (busy, second)]
