"""HTTP layer of the dashboard endpoint (docs/api.md "Dashboard")."""

from http import HTTPStatus
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response

from app.core.deps import current_staff
from app.core.errors import Problem
from app.modules.auth.sessions import StaffContext
from app.modules.dashboard import service
from app.modules.dashboard.schemas import DashboardSummary

_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNAUTHORIZED.value: {"model": Problem, "description": "Not signed in"},
    HTTPStatus.FORBIDDEN.value: {"model": Problem, "description": "Not allowed"},
}


def _no_store(response: Response) -> None:
    """Counts are per firm: no shared or browser cache may keep them."""
    response.headers["Cache-Control"] = "no-store"


dashboard_router = APIRouter(
    prefix="/dashboard", tags=["dashboard"], responses=_ERRORS, dependencies=[Depends(_no_store)]
)

Staff = Annotated[StaffContext, Depends(current_staff)]


@dashboard_router.get("/summary")
def get_summary(staff: Staff) -> DashboardSummary:
    """Open, overdue and due-soon requests, items awaiting review and completion (≤ 30 s old)."""
    return service.get_summary(staff)
