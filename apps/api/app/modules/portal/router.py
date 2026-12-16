"""HTTP layer of the client portal (docs/api.md "Client portal")."""

from http import HTTPStatus
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response

from app.core.cookies import PORTAL, clear_portal_cookie, cookie_name, set_portal_cookie
from app.core.deps import current_portal, rate_limit, request_meta
from app.core.errors import Problem
from app.modules.portal import service, sessions
from app.modules.portal.schemas import PortalView, SessionStart, SessionStarted
from app.modules.portal.sessions import PortalContext


def _no_store(response: Response) -> None:
    """Responses carry what the practice asks a client for, and the session cookie."""
    response.headers["Cache-Control"] = "no-store"


_UNAUTHENTICATED: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNAUTHORIZED.value: {"model": Problem, "description": "No live portal session"},
}

portal_router = APIRouter(prefix="/portal", tags=["portal"], dependencies=[Depends(_no_store)])

Portal = Annotated[PortalContext, Depends(current_portal)]


@portal_router.post(
    "/session",
    dependencies=[Depends(rate_limit("portal.start", "10/m"))],
    responses={
        HTTPStatus.NOT_FOUND.value: {"model": Problem, "description": "Link not usable"},
        HTTPStatus.TOO_MANY_REQUESTS.value: {"model": Problem, "description": "Rate limited"},
    },
)
def start_portal_session(
    body: SessionStart, request: Request, response: Response
) -> SessionStarted:
    """Exchange a link token for a portal session (the `cf_portal` cookie). Only this POST
    does it: opening the link page never starts a session. Any unusable link gives the same
    `404`."""
    started = sessions.start(body.token, request_meta(request))
    previous = request.cookies.get(cookie_name(PORTAL))
    # A second link (or a preview) in the same browser replaces the first. Resolving it first
    # costs two short transactions; starts are limited to 10 a minute per IP.
    if previous:
        sessions.end_token(previous)
    set_portal_cookie(response, started.token, sessions.ABSOLUTE_LIFETIME)
    return SessionStarted(firm_name=started.firm_name, request_title=started.request_title)


@portal_router.get("/request", responses=_UNAUTHENTICATED)
def get_portal_request(portal: Portal) -> PortalView:
    """The client's request: its items in order, each with the client's uploads."""
    return service.get_view(portal)


@portal_router.post(
    "/logout",
    status_code=HTTPStatus.NO_CONTENT,
    response_class=Response,
    responses=_UNAUTHENTICATED,
)
def portal_logout(portal: Portal, response: Response) -> None:
    """End the portal session (or preview)."""
    sessions.end(portal)
    clear_portal_cookie(response)
