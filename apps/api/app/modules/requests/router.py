"""HTTP layer of the request endpoints (docs/api.md "Requests and items")."""

from http import HTTPStatus
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.core.deps import current_staff
from app.core.errors import Problem
from app.modules.auth.sessions import StaffContext
from app.modules.requests import service
from app.modules.requests.schemas import (
    RequestCreate,
    RequestDetail,
    RequestListQuery,
    RequestPage,
    RequestUpdate,
)

_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNAUTHORIZED.value: {"model": Problem, "description": "Not signed in"},
    HTTPStatus.FORBIDDEN.value: {"model": Problem, "description": "Not allowed or CSRF failed"},
}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    HTTPStatus.NOT_FOUND.value: {"model": Problem, "description": "No such request"},
}
_CONFLICT: dict[int | str, dict[str, Any]] = {
    HTTPStatus.CONFLICT.value: {"model": Problem, "description": "Conflicts with current state"},
}
_PLAN_LIMIT: dict[int | str, dict[str, Any]] = {
    HTTPStatus.PAYMENT_REQUIRED.value: {"model": Problem, "description": "Plan limit reached"},
}


def _no_store(response: Response) -> None:
    """Responses carry client names and what the practice asks them for."""
    response.headers["Cache-Control"] = "no-store"


requests_router = APIRouter(
    prefix="/requests", tags=["requests"], responses=_ERRORS, dependencies=[Depends(_no_store)]
)

Staff = Annotated[StaffContext, Depends(current_staff)]


@requests_router.get("")
def list_requests(query: Annotated[RequestListQuery, Query()], staff: Staff) -> RequestPage:
    """Requests by due date, soonest first; filters combine."""
    return service.list_requests(staff, query)


@requests_router.post(
    "",
    status_code=HTTPStatus.CREATED,
    responses=_NOT_FOUND | _CONFLICT | _PLAN_LIMIT,
)
def create_request(body: RequestCreate, staff: Staff) -> RequestDetail:
    """A draft request from a template or ad hoc items; `402` when the plan's active clients
    are all in use."""
    return service.create_request(staff, body)


@requests_router.get("/{request_id}", responses=_NOT_FOUND)
def get_request(request_id: UUID, staff: Staff) -> RequestDetail:
    """A request with its items in order."""
    return service.get_request(staff, request_id)


@requests_router.patch("/{request_id}", responses=_NOT_FOUND | _CONFLICT)
def update_request(request_id: UUID, body: RequestUpdate, staff: Staff) -> RequestDetail:
    """Edit title, due date, assignee or reminders; `409 request_closed` once closed."""
    return service.update_request(staff, request_id, body)


@requests_router.post("/{request_id}/cancel", responses=_NOT_FOUND | _CONFLICT)
def cancel_request(request_id: UUID, staff: Staff) -> RequestDetail:
    """Cancel (reminders stop); `409 request_closed` when complete."""
    return service.cancel_request(staff, request_id)
