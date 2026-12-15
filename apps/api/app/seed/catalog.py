"""Document types and system checklist templates (docs/database.md §6), read once from the
JSON files in this package and validated against the same limits as the database CHECKs.

`create_app()` loads both files at startup, so a broken seed file fails the deploy (and the
tests), never a sign-up.
"""

import json
from functools import cache
from importlib import resources
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.modules.templates.models import TemplateRecurrence

DocTypeCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
MAX_ITEMS_PER_TEMPLATE = 50


class _Seed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DocType(_Seed):
    code: DocTypeCode
    label: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")] | None  # None: any


class SystemTemplateItem(_Seed):
    title: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    help_text: Annotated[str, StringConstraints(max_length=1000)] | None = None
    expected_doc_type: DocTypeCode
    required: bool
    allow_multiple: bool


class SystemTemplate(_Seed):
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    description: Annotated[str, StringConstraints(max_length=1000)] | None = None
    default_recurrence: TemplateRecurrence
    items: Annotated[
        tuple[SystemTemplateItem, ...], Field(min_length=1, max_length=MAX_ITEMS_PER_TEMPLATE)
    ]


class _DocTypesFile(_Seed):
    doc_types: Annotated[tuple[DocType, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _codes_are_unique(self) -> Self:
        codes = [doc_type.code for doc_type in self.doc_types]
        if len(codes) != len(set(codes)):
            raise ValueError("duplicate doc type code")
        if "other" not in codes:
            raise ValueError("the 'other' doc type (the column default) is required")
        return self


class _TemplatesFile(_Seed):
    templates: Annotated[tuple[SystemTemplate, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _names_are_unique(self) -> Self:
        names = [template.name for template in self.templates]
        if len(names) != len(set(names)):
            raise ValueError("duplicate template name")  # UNIQUE (firm_id, name)
        return self


def _read(name: str) -> bytes:
    return resources.files("app.seed").joinpath(name).read_bytes()


@cache
def doc_types() -> tuple[DocType, ...]:
    return _DocTypesFile.model_validate(json.loads(_read("doc_types.json"))).doc_types


@cache
def doc_type_codes() -> frozenset[str]:
    return frozenset(doc_type.code for doc_type in doc_types())


@cache
def system_templates() -> tuple[SystemTemplate, ...]:
    templates = _TemplatesFile.model_validate(json.loads(_read("system_templates.json"))).templates
    unknown = {
        item.expected_doc_type for template in templates for item in template.items
    } - doc_type_codes()
    if unknown:
        raise ValueError(f"system templates use unknown doc types: {sorted(unknown)}")
    return templates
