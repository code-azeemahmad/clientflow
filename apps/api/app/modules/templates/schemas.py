"""Response bodies of the template and doc type endpoints."""

from pydantic import BaseModel, ConfigDict


class DocTypeOut(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    code: str
    label: str
    country: str | None  # ISO 3166-1 alpha-2; None: applies everywhere


class DocTypeList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[DocTypeOut]
