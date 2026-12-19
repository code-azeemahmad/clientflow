"""Outbox API (docs/api.md "Demo" table: `/outbox`)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.pagination import DEFAULT_PAGE_SIZE, MAX_CURSOR_LENGTH, MAX_PAGE_SIZE
from app.modules.outbox.models import EmailStatus, NotSentReason

# `member_invite` and `digest` are for staff, not clients.
ClientEmailKind = Literal["request_initial", "reminder", "item_rejected", "request_complete"]


class OutboxQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: EmailStatus | None = None
    limit: Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE
    cursor: Annotated[str | None, Field(max_length=MAX_CURSOR_LENGTH)] = None


class EmailOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    request_id: UUID | None
    kind: ClientEmailKind
    to_email: str
    subject: str
    status: EmailStatus
    reason: NotSentReason | None  # null unless failed, or suppressed outside a demo
    created_at: datetime
    sent_at: datetime | None


class OutboxPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[EmailOut]
    next_cursor: str | None
