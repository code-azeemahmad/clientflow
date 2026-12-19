"""HTTP layer of the request endpoints (docs/api.md "Requests and items")."""

from http import HTTPStatus
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.cookies import PORTAL, cookie_name, set_portal_cookie
from app.core.deps import current_staff, firm_write_limit, request_meta
from app.core.errors import Problem
from app.core.plans import ITEM_WRITE_RATE, LINK_WRITE_RATE
from app.modules.auth.sessions import StaffContext
from app.modules.portal import sessions as portal_sessions
from app.modules.portal.links import PREVIEW_LIFETIME
from app.modules.recurrence import service as recurrence
from app.modules.reminders import service as reminders
from app.modules.requests import items, sending, service
from app.modules.requests.schemas import (
    ItemUpdate,
    LinkEmailOut,
    PreviewOut,
    RecurringList,
    ReminderResult,
    RequestCreate,
    RequestDetail,
    RequestListQuery,
    RequestPage,
    RequestUpdate,
    SendResult,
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
_EMAIL_LIMIT: dict[int | str, dict[str, Any]] = {
    HTTPStatus.TOO_MANY_REQUESTS.value: {
        "model": Problem,
        "description": "Rate limited (email or daily caps)",
    },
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
LinkWriter = Annotated[StaffContext, Depends(firm_write_limit("links.write", LINK_WRITE_RATE))]


@requests_router.get("")
def list_requests(query: Annotated[RequestListQuery, Query()], staff: Staff) -> RequestPage:
    """Requests by due date, soonest first; filters combine."""
    return service.list_requests(staff, query)


@requests_router.post(
    "",
    status_code=HTTPStatus.CREATED,
    responses=_NOT_FOUND | _CONFLICT | _PLAN_LIMIT | _EMAIL_LIMIT,
)
def create_request(body: RequestCreate, request: Request, staff: Staff) -> RequestDetail:
    """A draft request from a template or ad hoc items; `402` when the plan's active clients
    are all in use. `send_now` also sends it, as `POST /requests/{id}/send` does."""
    send = sending.send_on_create(staff, request_meta(request)) if body.send_now else None
    return service.create_request(staff, body, send, request_meta(request))


@requests_router.get("/recurring")  # before `/{request_id}`, which would take it as an id
def list_recurring(staff: Staff) -> RecurringList:
    """Requests that repeat until stopped, the next to go out first."""
    return recurrence.list_running(staff)


@requests_router.get("/{request_id}", responses=_NOT_FOUND)
def get_request(request_id: UUID, staff: Staff) -> RequestDetail:
    """A request with its items in order."""
    return service.get_request(staff, request_id)


@requests_router.patch("/{request_id}", responses=_NOT_FOUND | _CONFLICT)
def update_request(request_id: UUID, body: RequestUpdate, staff: Staff) -> RequestDetail:
    """Edit title, due date, assignee or reminders; `409 request_closed` once closed."""
    return service.update_request(staff, request_id, body)


@requests_router.post("/{request_id}/cancel", responses=_NOT_FOUND | _CONFLICT)
def cancel_request(request_id: UUID, request: Request, staff: Staff) -> RequestDetail:
    """Cancel (reminders stop); `409 request_closed` when complete."""
    return service.cancel_request(staff, request_id, request_meta(request))


@requests_router.post(
    "/{request_id}/send", responses=_NOT_FOUND | _CONFLICT | _PLAN_LIMIT | _EMAIL_LIMIT
)
def send_request(request_id: UUID, request: Request, staff: LinkWriter) -> SendResult:
    """Send a draft: the client is emailed a private portal link, which is never returned.
    `409 request_already_sent`, `request_closed`; `429` past the daily email caps."""
    return sending.send_request(staff, request_id, request_meta(request))


@requests_router.post("/{request_id}/portal-link", responses=_NOT_FOUND | _CONFLICT | _EMAIL_LIMIT)
def rotate_portal_link(request_id: UUID, request: Request, staff: LinkWriter) -> LinkEmailOut:
    """Email the client a new link: the old one and its sessions stop working at once.
    `409 request_not_sent` for a draft, `request_closed` once cancelled."""
    return sending.rotate_link(staff, request_id, request_meta(request))


@requests_router.post(
    "/{request_id}/remind",
    status_code=HTTPStatus.ACCEPTED,
    responses=_NOT_FOUND | _CONFLICT | _EMAIL_LIMIT,
)
def remind(request_id: UUID, request: Request, staff: LinkWriter) -> ReminderResult:
    """Email the client what is still missing, now; at most once an hour per request.
    `409 request_not_sent`, `request_closed`, `nothing_to_remind`; `429` also past the daily
    email caps."""
    return reminders.nudge(staff, request_id, request_meta(request))


@requests_router.post("/{request_id}/stop-recurrence", responses=_NOT_FOUND | _CONFLICT)
def stop_recurrence(request_id: UUID, request: Request, staff: Staff) -> RequestDetail:
    """Create no more requests in this series; this one is not changed.
    `409 request_not_recurring` for a one-off request."""
    return recurrence.stop(staff, request_id, request_meta(request))


@requests_router.post("/{request_id}/preview-portal", responses=_NOT_FOUND | _CONFLICT)
def preview_portal(
    request_id: UUID, request: Request, response: Response, staff: LinkWriter
) -> PreviewOut:
    """Open as client: a read-only portal session (2 h, audited) in the `cf_portal`
    cookie. `409 request_closed` once cancelled."""
    token = sending.open_preview(staff, request_id, request_meta(request))
    previous = request.cookies.get(cookie_name(PORTAL))
    if previous:  # the browser's earlier portal session (or preview) ends here
        portal_sessions.end_token(previous)
    set_portal_cookie(response, token, PREVIEW_LIFETIME)
    return PreviewOut(redirect="/p/preview")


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
    don't allow, `409 upload_checking` to accept or mark not needed during a file check."""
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
