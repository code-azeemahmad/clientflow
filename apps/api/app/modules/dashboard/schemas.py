"""Response of `GET /dashboard/summary` (docs/api.md "Dashboard")."""

from pydantic import BaseModel, ConfigDict, Field


class DashboardSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    open: int = Field(description="Requests in draft, sent or in progress")
    overdue: int = Field(description="Sent or in-progress requests past their due date")
    due_7d: int = Field(description="Sent or in-progress requests due today or in the next 7 days")
    awaiting_review: int = Field(
        description="Items of sent or in-progress requests waiting for staff: received or "
        "proposed as not applicable"
    )
    completion_pct: int | None = Field(
        description="Done items (accepted or not applicable) of sent or in-progress requests, "
        "as a whole percent rounded down; null when they have no items",
        ge=0,
        le=100,
    )
