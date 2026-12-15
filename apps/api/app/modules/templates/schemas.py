"""Request and response bodies of the template and doc type endpoints.

Template names and item titles reach clients (portal, reminder emails): one line, nothing a
mail client would turn into a link. Help text is shown in the portal as plain text.
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.core.validation import clean_name, looks_like_link, multi_line, one_line, raw_cap
from app.modules.templates.models import TemplateRecurrence
from app.seed.catalog import MAX_ITEMS_PER_TEMPLATE, DocTypeCode

TemplateName = Annotated[
    str, raw_cap(120), AfterValidator(clean_name), StringConstraints(min_length=1, max_length=120)
]


def _item_title(value: str) -> str:
    """One line, nothing a mail client would link: titles go into reminder emails."""
    line = one_line(value)
    if looks_like_link(line):
        raise ValueError("no web addresses or file names (write `P60`, not `P60.pdf`)")
    return line


ItemTitle = Annotated[
    str, raw_cap(200), AfterValidator(_item_title), StringConstraints(min_length=1, max_length=200)
]
Description = Annotated[
    str, raw_cap(1000), AfterValidator(multi_line), StringConstraints(max_length=1000)
]


def _blank_is_none(value: str | None) -> str | None:
    return value or None


OptionalText = Annotated[Description | None, AfterValidator(_blank_is_none)]


class DocTypeOut(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    code: str
    label: str
    country: str | None  # ISO 3166-1 alpha-2; None: applies everywhere


class DocTypeList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[DocTypeOut]


class TemplateItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: ItemTitle
    help_text: OptionalText = None
    expected_doc_type: DocTypeCode = "other"  # must be in the catalogue (checked by the service)
    required: bool = True
    allow_multiple: bool = True


class TemplateIn(BaseModel):
    """The whole template: `POST` creates it, `PUT` replaces it (items in the order given)."""

    model_config = ConfigDict(extra="forbid")

    name: TemplateName
    description: OptionalText = None
    default_recurrence: TemplateRecurrence = "none"
    items: Annotated[list[TemplateItemIn], Field(min_length=1, max_length=MAX_ITEMS_PER_TEMPLATE)]


class TemplateItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: UUID
    title: str
    help_text: str | None
    expected_doc_type: str
    required: bool
    allow_multiple: bool
    position: int


class TemplateSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str
    description: str | None
    default_recurrence: TemplateRecurrence
    item_count: int
    is_archived: bool
    updated_at: datetime


class TemplateList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[TemplateSummary]


class TemplateOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str
    description: str | None
    default_recurrence: TemplateRecurrence
    is_archived: bool
    created_at: datetime
    updated_at: datetime
    items: list[TemplateItemOut]


class TemplateListQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    archived: bool = False
