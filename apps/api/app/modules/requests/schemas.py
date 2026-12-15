"""Request summaries shown in lists and the client workspace (docs/api.md)."""

from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.modules.requests.models import RequestStatus


class Progress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    done: int  # accepted or not applicable
    total: int  # every item


class RequestSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    title: str
    due_date: date
    status: RequestStatus
    progress: Progress
    overdue: bool
