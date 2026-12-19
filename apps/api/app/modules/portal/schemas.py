"""Request and response bodies of the client portal (docs/api.md "Client portal").

What a client sees is deliberately small: their own request, never staff names, review
details other than a rejection note, or other clients' anything.
"""

from datetime import date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from pydantic_core import PydanticCustomError

from app.core.validation import one_line, raw_cap
from app.modules.requests.models import ItemStatus, RequestStatus
from app.modules.requests.schemas import ClientNote
from app.modules.uploads.models import MAX_UPLOAD_BYTES

MAX_FILENAME_LENGTH = 255  # uploads.original_filename CHECK

# What the portal shows for an upload (docs/api.md): `warning` arrives with AI checks (P6).
UploadState = Literal[
    "uploading",
    "checking",
    "looks_good",
    "warning",
    "rejected_by_staff",
    "accepted",
    "file_rejected",
]


class SessionStart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Shape is checked by the service so a malformed token gets the same `404` as an unknown
    # one; the cap only keeps the body small.
    token: str = Field(max_length=100)


class SessionStarted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    firm_name: str
    request_title: str


class PortalFirm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    is_demo: bool  # the page warns to use made-up documents only


class PortalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    due_date: date
    status: RequestStatus


class PortalUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    filename: str
    state: UploadState
    removable: bool  # false for a file sent through an earlier link: only staff remove it
    warning: str | None = None  # friendly message for `warning` (P6)


class PortalItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    title: str
    help_text: str | None
    required: bool
    allow_multiple: bool  # false: the current file goes before another is sent
    status: ItemStatus
    status_note: str | None  # the rejection note, or the client's own "I don't have this" note
    uploads: list[PortalUpload]


class PortalView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    firm: PortalFirm
    request: PortalRequest
    items: list[PortalItem]
    is_preview: bool


# --- uploads and "I don't have this" (T4.5) ---------------------------------------------------


def _clean_filename(value: str) -> str:
    """The client's own name for the file, for display only (never a path): the last path
    part, one visible line."""
    name = one_line(value.replace("\\", "/").rsplit("/", 1)[-1])
    if not name or name in {".", ".."}:
        raise ValueError("a file name is required")
    return name


FileName = Annotated[
    str,
    raw_cap(MAX_FILENAME_LENGTH),
    AfterValidator(_clean_filename),
    StringConstraints(min_length=1, max_length=MAX_FILENAME_LENGTH),
]


class UploadCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: UUID
    filename: FileName
    content_type: Literal["application/pdf", "image/jpeg", "image/png"]
    size_bytes: int = Field(ge=1, le=MAX_UPLOAD_BYTES)  # demo firms: 5 MB, checked by the service


class UploadHeaders(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    content_type: str = Field(alias="Content-Type", serialization_alias="Content-Type")


class UploadCreated(BaseModel):
    """`url` is a presigned PUT: returned once, never stored or logged."""

    model_config = ConfigDict(extra="forbid")

    upload_id: UUID
    url: str
    headers: UploadHeaders
    expires_at: datetime


class UploadCompleted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["checking", "file_rejected"]


class NotApplicableIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: ClientNote  # staff read it before confirming; blank -> `422 note_required`

    @model_validator(mode="after")
    def _note_given(self) -> Self:
        if self.note is None:
            raise PydanticCustomError("note_required", "Say why you don't have this document.")
        return self
