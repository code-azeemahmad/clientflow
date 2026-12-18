"""Notifications API (docs/api.md "Notifications, audit, billing")."""

from datetime import datetime
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.pagination import DEFAULT_PAGE_SIZE, MAX_CURSOR_LENGTH, MAX_PAGE_SIZE
from app.modules.notifications.service import MAX_READ_IDS


class NotificationQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unread: bool = False
    limit: Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE
    cursor: Annotated[str | None, Field(max_length=MAX_CURSOR_LENGTH)] = None


class NotificationOut(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: UUID
    kind: str
    title: str
    link_path: str | None
    payload: dict[str, Any]
    read_at: datetime | None
    created_at: datetime


class NotificationPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[NotificationOut]
    next_cursor: str | None


class MarkRead(BaseModel):
    """Either `ids` (at most 100) or `all: true`."""

    model_config = ConfigDict(extra="forbid")

    ids: Annotated[list[UUID] | None, Field(min_length=1, max_length=MAX_READ_IDS)] = None
    all: bool = False

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        if (self.ids is None) == (not self.all):
            raise ValueError("Send either ids or all: true.")
        return self
