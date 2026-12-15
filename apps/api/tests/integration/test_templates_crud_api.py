"""Templates API (T3.4, docs/api.md "Templates and doc types"): real database (app role, RLS)."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Connection, func, select

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.security import hash_token
from app.main import create_app
from app.modules.templates import service
from app.modules.templates.models import ChecklistTemplate, TemplateItem
from tests.factories import (
    make_firm,
    make_staff,
    make_staff_session,
    make_template,
    make_template_item,
)
from tests.support import csrf_browser

TEMPLATES = "/api/v1/templates"
ITEM = {"title": "Bank statements", "expected_doc_type": "bank_statement"}
BODY: dict[str, Any] = {
    "name": "Quarterly VAT",
    "description": "Everything for the quarter.\nThanks!",
    "default_recurrence": "quarterly",
    "items": [ITEM, {"title": "Sales invoices", "required": False, "allow_multiple": False}],
}


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    get_settings.cache_clear()
    return create_app()


@pytest.fixture
def firm_id(db: Connection) -> UUID:
    return make_firm()


@pytest.fixture
def staff(app: FastAPI, firm_id: UUID) -> TestClient:
    return _signed_in(app, firm_id)


def _signed_in(app: FastAPI, firm_id: UUID) -> TestClient:
    user_id = make_staff(firm_id, "staff")
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, user_id, token_hash=hash_token(token), mfa_verified=True)
    browser = csrf_browser(app)
    browser.cookies.set("cf_session", token)
    return browser


def _field_errors(response: Response) -> set[tuple[str, str]]:
    assert response.status_code == 422, response.text
    return {(error["field"], error["code"]) for error in response.json()["errors"]}


def _item_rows(firm_id: UUID, template_id: UUID) -> list[tuple[int, str]]:
    with tenant_session(firm_id) as db:
        rows = db.execute(
            select(TemplateItem.position, TemplateItem.title)
            .where(TemplateItem.template_id == template_id)
            .order_by(TemplateItem.position)
        ).all()
    return [tuple(row) for row in rows]  # type: ignore[misc]


# --- create -----------------------------------------------------------------------------------


def test_create_returns_the_template_with_items_in_order(staff: TestClient) -> None:
    response = staff.post(TEMPLATES, json=BODY)

    assert response.status_code == 201
    template = response.json()
    assert (template["name"], template["default_recurrence"], template["is_archived"]) == (
        "Quarterly VAT",
        "quarterly",
        False,
    )
    assert template["description"] == "Everything for the quarter.\nThanks!"
    items = [
        (i["position"], i["title"], i["expected_doc_type"], i["required"], i["allow_multiple"])
        for i in template["items"]
    ]
    assert items == [
        (0, "Bank statements", "bank_statement", True, True),
        (1, "Sales invoices", "other", False, False),
    ]


def test_a_template_name_is_used_once_per_firm_even_when_archived(
    app: FastAPI, staff: TestClient, firm_id: UUID
) -> None:
    make_template(firm_id, name="Quarterly VAT", is_archived=True)

    taken = staff.post(TEMPLATES, json=BODY)
    other_firm = _signed_in(app, make_firm()).post(TEMPLATES, json=BODY)

    assert (taken.status_code, taken.json()["code"]) == (409, "template_name_taken")
    assert other_firm.status_code == 201


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"name": ""}, ("name", "too_short")),
        ({"name": "x" * 121}, ("name", "too_long")),
        ({"name": "See evil.example"}, ("name", "value_error")),
        ({"description": "x" * 1001}, ("description", "too_long")),
        ({"default_recurrence": "weekly"}, ("default_recurrence", "literal_error")),
        ({"items": []}, ("items", "too_short")),
        ({"items": [ITEM] * 51}, ("items", "too_long")),
        ({"items": [{"title": ""}]}, ("items.0.title", "too_short")),
        ({"items": [{"title": "Visit pay-now.com"}]}, ("items.0.title", "value_error")),
        ({"items": [{"title": "x", "help_text": "x" * 1001}]}, ("items.0.help_text", "too_long")),
        (
            {"items": [{"title": "x", "expected_doc_type": "P60"}]},
            ("items.0.expected_doc_type", "string_pattern_mismatch"),
        ),
        ({"items": [{"title": "x", "position": 3}]}, ("items.0.position", "extra_forbidden")),
        ({"is_archived": True}, ("is_archived", "extra_forbidden")),
    ],
)
def test_create_validates_every_field(
    staff: TestClient, change: dict[str, Any], error: tuple[str, str]
) -> None:
    assert error in _field_errors(staff.post(TEMPLATES, json=BODY | change))


def test_item_doc_types_must_be_in_the_catalogue(staff: TestClient, firm_id: UUID) -> None:
    items = [ITEM, {"title": "Mystery", "expected_doc_type": "crystal_ball"}]

    response = staff.post(TEMPLATES, json=BODY | {"items": items})

    assert _field_errors(response) == {("items.1.expected_doc_type", "unknown_doc_type")}
    with tenant_session(firm_id) as db:
        assert db.scalar(select(func.count()).select_from(ChecklistTemplate)) == 0


def test_blank_help_text_and_description_become_null(staff: TestClient) -> None:
    body = BODY | {"description": " \n ", "items": [ITEM | {"help_text": "  "}]}

    template = staff.post(TEMPLATES, json=body).json()

    assert (template["description"], template["items"][0]["help_text"]) == (None, None)


def test_a_firm_cannot_exceed_the_template_cap(
    staff: TestClient, firm_id: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "MAX_TEMPLATES_PER_FIRM", 2)
    make_template(firm_id)
    make_template(firm_id, is_archived=True)  # archived templates still count

    response = staff.post(TEMPLATES, json=BODY)

    assert (response.status_code, response.json()["code"]) == (409, "template_limit_reached")


# --- list and read ----------------------------------------------------------------------------


def test_list_shows_live_or_archived_templates_by_name_with_item_counts(
    staff: TestClient, firm_id: UUID
) -> None:
    b = make_template(firm_id, name="B")
    a = make_template(firm_id, name="A")
    make_template_item(firm_id, b, 0)
    make_template_item(firm_id, b, 1)
    make_template(firm_id, name="Old", is_archived=True)

    live = staff.get(TEMPLATES).json()["items"]
    archived = staff.get(TEMPLATES, params={"archived": "true"}).json()["items"]

    assert [(t["id"], t["item_count"]) for t in live] == [(str(a), 0), (str(b), 2)]
    assert [t["name"] for t in archived] == ["Old"]


def test_list_rejects_unknown_query_parameters(staff: TestClient) -> None:
    assert ("sort", "extra_forbidden") in _field_errors(staff.get(TEMPLATES, params={"sort": "x"}))


def test_get_returns_items_in_position_order(staff: TestClient, firm_id: UUID) -> None:
    template = make_template(firm_id)
    make_template_item(firm_id, template, 1, title="Second")
    make_template_item(firm_id, template, 0, title="First")

    response = staff.get(f"{TEMPLATES}/{template}")

    assert response.status_code == 200
    assert [i["title"] for i in response.json()["items"]] == ["First", "Second"]


# --- replace ----------------------------------------------------------------------------------


def test_put_replaces_the_template_and_all_its_items(staff: TestClient, firm_id: UUID) -> None:
    template = make_template(firm_id, name="Old name")
    old_item = make_template_item(firm_id, template, 0, title="Old item")
    make_template_item(firm_id, template, 1, title="Gone")
    body = BODY | {"items": [{"title": "New first"}, {"title": "Old item"}]}

    response = staff.put(f"{TEMPLATES}/{template}", json=body)

    assert response.status_code == 200
    replaced = response.json()
    assert (replaced["name"], replaced["default_recurrence"]) == ("Quarterly VAT", "quarterly")
    assert [i["title"] for i in replaced["items"]] == ["New first", "Old item"]
    assert str(old_item) not in {i["id"] for i in replaced["items"]}
    assert _item_rows(firm_id, template) == [(0, "New first"), (1, "Old item")]
    assert replaced["updated_at"] >= replaced["created_at"]


def test_put_of_only_new_items_still_marks_the_template_changed(
    staff: TestClient, firm_id: UUID
) -> None:
    long_ago = datetime(2026, 1, 1, tzinfo=UTC)
    template = make_template(
        firm_id,
        name=BODY["name"],
        description=BODY["description"],
        default_recurrence=BODY["default_recurrence"],
        updated_at=long_ago,
    )
    make_template_item(firm_id, template, 0, title="Old item")

    response = staff.put(f"{TEMPLATES}/{template}", json=BODY)

    assert datetime.fromisoformat(response.json()["updated_at"]) > long_ago


def test_put_clears_the_description_when_left_out(staff: TestClient, firm_id: UUID) -> None:
    template = make_template(firm_id, description="Old")

    body = {key: value for key, value in BODY.items() if key != "description"}
    response = staff.put(f"{TEMPLATES}/{template}", json=body)

    assert response.json()["description"] is None


def test_put_refuses_another_templates_name_and_changes_nothing(
    staff: TestClient, firm_id: UUID
) -> None:
    make_template(firm_id, name="Quarterly VAT")
    template = make_template(firm_id, name="Mine")
    make_template_item(firm_id, template, 0, title="Keep")

    response = staff.put(f"{TEMPLATES}/{template}", json=BODY)

    assert (response.status_code, response.json()["code"]) == (409, "template_name_taken")
    assert _item_rows(firm_id, template) == [(0, "Keep")]


def test_put_with_an_unknown_doc_type_changes_nothing(staff: TestClient, firm_id: UUID) -> None:
    template = make_template(firm_id, name="Mine")
    make_template_item(firm_id, template, 0, title="Keep")
    body = BODY | {"items": [{"title": "x", "expected_doc_type": "crystal_ball"}]}

    response = staff.put(f"{TEMPLATES}/{template}", json=body)

    assert response.status_code == 422
    assert _item_rows(firm_id, template) == [(0, "Keep")]


def test_an_archived_template_cannot_be_replaced(staff: TestClient, firm_id: UUID) -> None:
    template = make_template(firm_id, is_archived=True)

    response = staff.put(f"{TEMPLATES}/{template}", json=BODY)

    assert (response.status_code, response.json()["code"]) == (409, "template_archived")


# --- archive ----------------------------------------------------------------------------------


def test_delete_archives_and_keeps_the_items(staff: TestClient, firm_id: UUID) -> None:
    template = make_template(firm_id)
    make_template_item(firm_id, template, 0)

    first = staff.delete(f"{TEMPLATES}/{template}")
    again = staff.delete(f"{TEMPLATES}/{template}")

    assert (first.status_code, again.status_code) == (204, 204)
    assert first.content == b""
    assert staff.get(f"{TEMPLATES}/{template}").json()["is_archived"] is True
    assert len(_item_rows(firm_id, template)) == 1


# --- tenancy ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "body"), [("GET", None), ("PUT", BODY), ("DELETE", None)])
def test_another_firms_template_is_not_found(
    staff: TestClient, method: str, body: dict[str, Any] | None
) -> None:
    other_firm = make_firm()
    foreign = make_template(other_firm, name="Theirs")
    make_template_item(other_firm, foreign, 0, title="Theirs")

    response = staff.request(method, f"{TEMPLATES}/{foreign}", json=body)

    assert response.status_code == 404
    with tenant_session(other_firm) as db:
        row = db.execute(
            select(ChecklistTemplate.name, ChecklistTemplate.is_archived).where(
                ChecklistTemplate.id == foreign
            )
        ).one()
    assert tuple(row) == ("Theirs", False)
    assert _item_rows(other_firm, foreign) == [(0, "Theirs")]


def test_the_list_hides_other_firms_templates(staff: TestClient) -> None:
    make_template(make_firm(), name="Theirs")

    assert staff.get(TEMPLATES).json()["items"] == []
