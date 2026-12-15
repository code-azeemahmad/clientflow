"""The JSON seed files load, match database.md §6 and are rejected when inconsistent."""

import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import get_settings
from app.main import create_app
from app.seed import catalog

DOCUMENTED_CODES = {  # docs/database.md §6
    "bank_statement", "sales_invoice", "purchase_receipt", "expense_receipt",
    "rental_statement", "mortgage_statement", "p60", "p11d", "payslip", "pension_statement",
    "dividend_voucher", "interest_certificate", "vat_return", "id_document",
    "proof_of_address", "contract", "other",
}  # fmt: skip


@pytest.fixture
def fresh_catalog() -> Iterator[None]:
    """Each test reads the files again (the loaders are cached for the process)."""
    for loader in (catalog.doc_types, catalog.doc_type_codes, catalog.system_templates):
        loader.cache_clear()
    yield
    for loader in (catalog.doc_types, catalog.doc_type_codes, catalog.system_templates):
        loader.cache_clear()


def _serve(monkeypatch: pytest.MonkeyPatch, files: dict[str, Any]) -> None:
    real_read = catalog._read
    monkeypatch.setattr(
        catalog,
        "_read",
        lambda name: json.dumps(files[name]).encode() if name in files else real_read(name),
    )


def test_doc_types_are_the_documented_codes() -> None:
    codes = [doc_type.code for doc_type in catalog.doc_types()]

    assert set(codes) == DOCUMENTED_CODES
    assert len(codes) == len(DOCUMENTED_CODES)


def test_uk_only_doc_types_are_marked_gb() -> None:
    countries = {doc_type.code: doc_type.country for doc_type in catalog.doc_types()}

    assert {code for code, country in countries.items() if country} == {"p60", "p11d", "vat_return"}
    assert set(countries.values()) == {None, "GB"}


def test_there_are_three_system_templates_with_known_doc_types() -> None:
    templates = catalog.system_templates()

    assert [(t.name, t.default_recurrence, len(t.items)) for t in templates] == [
        ("UK MTD quarterly", "quarterly", 4),
        ("UK year-end", "annual", 6),
        ("General onboarding", "none", 3),
    ]
    used = {item.expected_doc_type for template in templates for item in template.items}
    assert used <= catalog.doc_type_codes()


@pytest.mark.usefixtures("fresh_catalog")
def test_a_template_with_an_unknown_doc_type_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    item = {
        "title": "T",
        "expected_doc_type": "tax_magic",
        "required": True,
        "allow_multiple": False,
    }
    _serve(
        monkeypatch,
        {"system_templates.json": {"templates": [
            {"name": "X", "default_recurrence": "none", "items": [item]}
        ]}},
    )  # fmt: skip

    with pytest.raises(ValueError, match="tax_magic"):
        catalog.system_templates()


def _template(**overrides: Any) -> dict[str, Any]:
    item = {"title": "T", "expected_doc_type": "other", "required": True, "allow_multiple": True}
    return {"name": "X", "default_recurrence": "none", "items": [item]} | overrides


def _item(**overrides: Any) -> dict[str, Any]:
    return {
        "title": "T",
        "expected_doc_type": "other",
        "required": True,
        "allow_multiple": True,
    } | overrides


DOC_TYPES, TEMPLATES = "doc_types.json", "system_templates.json"
INCONSISTENT: list[tuple[str, Callable[[], object], dict[str, Any], str]] = [
    (
        DOC_TYPES,
        catalog.doc_types,
        {"doc_types": [{"code": "other", "label": "A", "country": None}] * 2},
        "duplicate doc type code",
    ),
    (
        DOC_TYPES,
        catalog.doc_types,
        {"doc_types": [{"code": "payslip", "label": "Payslip", "country": None}]},
        "'other' doc type",
    ),
    (
        DOC_TYPES,
        catalog.doc_types,
        {"doc_types": [{"code": "Other", "label": "Other", "country": None}]},
        "string_pattern_mismatch",
    ),
    (
        TEMPLATES,
        catalog.system_templates,
        {"templates": [_template(items=[_item(title="x" * 201)])]},
        "string_too_long",
    ),
    (
        TEMPLATES,
        catalog.system_templates,
        {"templates": [_template(default_recurrence="weekly")]},
        "default_recurrence",
    ),
    (TEMPLATES, catalog.system_templates, {"templates": [_template(items=[])]}, "too_short"),
    (
        TEMPLATES,
        catalog.system_templates,
        {"templates": [_template(items=[_item()] * (catalog.MAX_ITEMS_PER_TEMPLATE + 1))]},
        "too_long",
    ),
    (
        TEMPLATES,
        catalog.system_templates,
        {"templates": [_template()] * 2},
        "duplicate template name",
    ),
]


@pytest.mark.usefixtures("fresh_catalog")
@pytest.mark.parametrize(("file", "load", "content", "message"), INCONSISTENT)
def test_an_inconsistent_seed_file_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    file: str,
    load: Callable[[], object],
    content: dict[str, Any],
    message: str,
) -> None:
    _serve(monkeypatch, {file: content})

    with pytest.raises(ValidationError, match=message):
        load()


@pytest.mark.usefixtures("fresh_catalog")
def test_the_app_refuses_to_start_with_a_broken_seed_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fails the deploy, so sign-up can't answer 500 only for unregistered addresses."""
    _serve(monkeypatch, {TEMPLATES: {"templates": [_template(default_recurrence="weekly")]}})
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()

    with pytest.raises(ValidationError, match="default_recurrence"):
        create_app()
