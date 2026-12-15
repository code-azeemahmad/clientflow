"""HTTP layer of the request endpoints (docs/api.md "Requests and items")."""

from http import HTTPStatus
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.deps import current_staff, firm_write_limit, request_meta
from app.core.errors import Problem
from app.core.plans import ITEM_WRITE_RATE
from app.modules.auth.sessions import StaffContext
from app.modules.requests import items, service
from app.modules.requests.schemas import (
    ItemUpdate,
    RequestCreate,
    RequestDetail,
    RequestListQuery,
    RequestPage,
    RequestUpdate,
)
from app.modules.templates.schemas import TemplateItemIn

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
# Item writes also count against a per-firm rate (abuse cap, owner 2026-12-15).
ItemWriter = Annotated[StaffContext, Depends(firm_write_limit("items.write", ITEM_WRITE_RATE))]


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


@requests_router.post(
    "/{request_id}/items", status_code=HTTPStatus.CREATED, responses=_NOT_FOUND | _CONFLICT
)
def add_item(request_id: UUID, body: TemplateItemIn, staff: ItemWriter) -> RequestDetail:
    """Append an item; `409 item_limit_reached` past 50, `request_closed` once closed."""
    return items.add_item(staff, request_id, body)


@requests_router.patch("/{request_id}/items/{item_id}", responses=_NOT_FOUND | _CONFLICT)
def update_item(
    request_id: UUID, item_id: UUID, body: ItemUpdate, request: Request, staff: ItemWriter
) -> RequestDetail:
    """Review (accept / reject with a note / not applicable / missing) and/or move an item;
    the request's status follows. `409 invalid_item_transition` for a move the review rules
    don't allow."""
    return items.update_item(staff, request_id, item_id, body, request_meta(request))


@requests_router.delete(
    "/{request_id}/items/{item_id}",
    status_code=HTTPStatus.NO_CONTENT,
    responses=_NOT_FOUND | _CONFLICT,
)
def delete_item(request_id: UUID, item_id: UUID, request: Request, staff: ItemWriter) -> Response:
    """Remove an item (audited); `409 item_has_accepted_uploads` or `last_item`."""
    items.delete_item(staff, request_id, item_id, request_meta(request))
    return Response(status_code=HTTPStatus.NO_CONTENT)
