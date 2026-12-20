"""What staff see of an AI check (docs/api.md "Uploads and review")."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.pagination import DEFAULT_PAGE_SIZE, MAX_CURSOR_LENGTH, MAX_PAGE_SIZE
from app.modules.classification.checks import ReasonCode
from app.modules.classification.models import Decision


class AiCheckOut(BaseModel):
    """The newest result. The model's own words are never stored, so there are none here."""

    model_config = ConfigDict(extra="forbid")

    decision: Decision
    reason_codes: list[ReasonCode]
    doc_type: str | None  # what the file looks like: a code of the document type list
    period_start: date | None
    period_end: date | None
    document_year: int | None
    is_legible: bool | None
    confidence: float | None
    name_match_score: float | None  # null: no name on the document
    checked_at: datetime


class ReviewQueueQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE
    cursor: Annotated[str | None, Field(max_length=MAX_CURSOR_LENGTH)] = None


class RevalidateAccepted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["queued"] = "queued"
    upload_id: UUID
