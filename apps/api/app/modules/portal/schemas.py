"""Request and response bodies of the client portal (docs/api.md "Client portal").

What a client sees is deliberately small: their own request, never staff names, review
details other than a rejection note, or other clients' anything.
"""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.requests.models import ItemStatus, RequestStatus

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
    warning: str | None = None  # friendly message for `warning` (P6)


class PortalItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    title: str
    help_text: str | None
    required: bool
    status: ItemStatus
    status_note: str | None  # the rejection note, or the client's own "I don't have this" note
    uploads: list[PortalUpload]


class PortalView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    firm: PortalFirm
    request: PortalRequest
    items: list[PortalItem]
    is_preview: bool
