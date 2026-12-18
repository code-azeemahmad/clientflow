"""Staff upload actions (docs/api.md §4 "Uploads and review")."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class UploadMove(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: UUID


class DownloadUrlOut(BaseModel):
    """A 60 s attachment URL: never log it, never cache the response."""

    model_config = ConfigDict(extra="forbid")

    url: str
    expires_at: datetime
