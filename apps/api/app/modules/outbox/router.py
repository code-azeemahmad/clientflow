"""The Outbox page. HTTP only: the rules live in `outbox/listing.py`."""

from http import HTTPStatus
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse

from app.core.deps import current_staff
from app.core.errors import Problem
from app.modules.auth.sessions import StaffContext
from app.modules.outbox import listing
from app.modules.outbox.schemas import OutboxPage, OutboxQuery

_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNAUTHORIZED.value: {"model": Problem, "description": "Not signed in"},
    HTTPStatus.FORBIDDEN.value: {"model": Problem, "description": "Not allowed"},
}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    HTTPStatus.NOT_FOUND.value: {"model": Problem, "description": "No such email"},
}
# Opened directly, the email runs no script, loads nothing and has no access to our origin.
_PREVIEW_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "sandbox; default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
}

outbox_router = APIRouter(prefix="/outbox", tags=["outbox"], responses=_ERRORS)

Staff = Annotated[StaffContext, Depends(current_staff)]


@outbox_router.get("")
def list_outbox(
    query: Annotated[OutboxQuery, Query()], staff: Staff, response: Response
) -> OutboxPage:
    """The firm's emails to clients, newest first."""
    response.headers["Cache-Control"] = "no-store"  # client names and addresses
    return listing.list_emails(staff, query)


@outbox_router.get("/{message_id}/preview", response_class=HTMLResponse, responses=_NOT_FOUND)
def preview_email(message_id: UUID, staff: Staff) -> HTMLResponse:
    """The email as the client gets it, without their private link."""
    return HTMLResponse(listing.preview_html(staff, message_id), headers=_PREVIEW_HEADERS)
