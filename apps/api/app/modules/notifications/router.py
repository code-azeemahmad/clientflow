"""Staff notifications. HTTP only: the rules live in `notifications/service.py`."""

from http import HTTPStatus
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response

from app.core.deps import current_staff
from app.core.errors import Problem
from app.modules.auth.sessions import StaffContext
from app.modules.notifications import service
from app.modules.notifications.schemas import (
    MarkRead,
    NotificationOut,
    NotificationPage,
    NotificationQuery,
)

UNREAD_HEADER = "X-Unread-Count"

_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNAUTHORIZED.value: {"model": Problem, "description": "Not signed in"},
    HTTPStatus.FORBIDDEN.value: {"model": Problem, "description": "Not allowed or CSRF failed"},
}


def _no_store(response: Response) -> None:
    """Titles name clients and documents; the bell polls, so never serve a stale page."""
    response.headers["Cache-Control"] = "no-store"


notifications_router = APIRouter(
    prefix="/notifications",
    tags=["notifications"],
    responses=_ERRORS,
    dependencies=[Depends(_no_store)],
)

Staff = Annotated[StaffContext, Depends(current_staff)]


@notifications_router.get(
    "",
    responses={
        HTTPStatus.OK.value: {
            "headers": {
                UNREAD_HEADER: {
                    "description": "The caller's unread notifications, whatever the filter",
                    "schema": {"type": "integer"},
                }
            }
        }
    },
)
def list_notifications(
    query: Annotated[NotificationQuery, Query()], staff: Staff, response: Response
) -> NotificationPage:
    """The caller's notifications, newest first (`?unread=true` for unread only)."""
    found = service.list_notifications(
        staff, unread_only=query.unread, cursor=query.cursor, limit=query.limit
    )
    response.headers[UNREAD_HEADER] = str(found.unread)
    return NotificationPage(
        items=[NotificationOut.model_validate(row) for row in found.items],
        next_cursor=found.next_cursor,
    )


@notifications_router.post("/read", status_code=HTTPStatus.NO_CONTENT)
def mark_read(body: MarkRead, staff: Staff) -> Response:
    """Mark the caller's notifications read: `{ids: [...]}` or `{all: true}`. Ids that are not
    the caller's are ignored."""
    service.mark_read(staff, body.ids)
    return Response(status_code=HTTPStatus.NO_CONTENT, headers={"Cache-Control": "no-store"})
