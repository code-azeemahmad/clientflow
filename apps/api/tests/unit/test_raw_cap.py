"""Length checks run on the raw input before cleaning (cleaning a huge string is slow)."""

import time
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from app.modules.clients.schemas import ClientCreate
from app.modules.templates.schemas import TemplateIn

HUGE = "x" * 5_000_000
CASES: list[tuple[type[BaseModel], dict[str, Any], str]] = [
    (ClientCreate, {"display_name": HUGE, "email": "a@example.com"}, "display_name"),
    (ClientCreate, {"display_name": "A", "email": "a@example.com", "notes": HUGE}, "notes"),
    (TemplateIn, {"name": HUGE, "items": [{"title": "x"}]}, "name"),
    (TemplateIn, {"name": "T", "items": [{"title": HUGE}]}, "items.0.title"),
    (TemplateIn, {"name": "T", "items": [{"title": "x", "help_text": HUGE}]}, "items.0.help_text"),
]


@pytest.mark.parametrize(("model", "body", "field"), CASES)
def test_an_oversized_field_is_refused_before_it_is_cleaned(
    model: type[BaseModel], body: dict[str, Any], field: str
) -> None:
    started = time.perf_counter()
    with pytest.raises(ValidationError) as raised:
        model.model_validate(body)

    assert time.perf_counter() - started < 0.1
    errors = raised.value.errors()
    assert any(
        ".".join(map(str, e["loc"])) == field and e["type"] == "string_too_long" for e in errors
    )


def test_invisible_characters_removed_by_cleaning_still_fit() -> None:
    notes = "x" * 1999 + "\u200b" * 50

    client = ClientCreate.model_validate(
        {"display_name": "A", "email": "a@example.com", "notes": notes}
    )

    assert client.notes == "x" * 1999
