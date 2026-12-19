"""HTTP layer of the client portal (docs/api.md "Client portal")."""

from http import HTTPStatus
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.core.cookies import PORTAL, clear_portal_cookie, cookie_name, set_portal_cookie
from app.core.deps import current_portal, rate_limit, request_meta
from app.core.errors import Problem
from app.core.plans import UPLOAD_COMPLETE_RATE, UPLOAD_PRESIGN_RATE
from app.core.ratelimit import enforce, identity, parse_rate
from app.modules.portal import service, sessions
from app.modules.portal.schemas import (
    NotApplicableIn,
    PortalView,
    SessionStart,
    SessionStarted,
    UploadCompleted,
    UploadCreate,
    UploadCreated,
    UploadHeaders,
)
from app.modules.portal.sessions import PortalContext
from app.modules.uploads import service as uploads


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


_UPLOAD_ERRORS: dict[int | str, dict[str, Any]] = _UNAUTHENTICATED | {
    HTTPStatus.FORBIDDEN.value: {"model": Problem, "description": "Preview, or CSRF failed"},
    HTTPStatus.NOT_FOUND.value: {"model": Problem, "description": "No such item or upload"},
    HTTPStatus.CONFLICT.value: {"model": Problem, "description": "Conflicts with current state"},
}


_PRESIGN_RATE = parse_rate(UPLOAD_PRESIGN_RATE)
_COMPLETE_RATE = parse_rate(UPLOAD_COMPLETE_RATE)


def _presign_limit(portal: Portal) -> PortalContext:
    """30 presigns an hour per portal link (a new session does not reset it; previews have no
    link and are refused by the service); fails closed (docs/api.md §5)."""
    enforce("portal.uploads", _PRESIGN_RATE, identity(str(portal.link_id or portal.session_id)))
    return portal


def _complete_limit(portal: Portal) -> PortalContext:
    """60 completions an hour per portal link: each one costs storage calls. Fails closed."""
    enforce("portal.completes", _COMPLETE_RATE, identity(str(portal.link_id or portal.session_id)))
    return portal


Uploader = Annotated[PortalContext, Depends(_presign_limit)]
Completer = Annotated[PortalContext, Depends(_complete_limit)]


@portal_router.post(
    "/uploads",
    status_code=HTTPStatus.CREATED,
    responses=_UPLOAD_ERRORS
    | {
        HTTPStatus.PAYMENT_REQUIRED.value: {"model": Problem, "description": "Storage full"},
        HTTPStatus.TOO_MANY_REQUESTS.value: {"model": Problem, "description": "Rate limited"},
    },
)
def create_upload(body: UploadCreate, portal: Uploader) -> UploadCreated:
    """Start an upload: a presigned PUT (5 min) for the browser to send the file to storage.
    The URL is returned once and never stored. Previews get `403 preview_read_only`."""
    presigned = uploads.presign(
        portal, body.item_id, body.filename, body.content_type, body.size_bytes
    )
    return UploadCreated(
        upload_id=presigned.upload_id,
        url=presigned.url,
        headers=UploadHeaders(content_type=presigned.content_type),
        expires_at=presigned.expires_at,
    )


@portal_router.post(
    "/uploads/{upload_id}/complete",
    status_code=HTTPStatus.ACCEPTED,
    responses=_UPLOAD_ERRORS
    | {
        HTTPStatus.PAYMENT_REQUIRED.value: {"model": Problem, "description": "Storage full"},
        HTTPStatus.TOO_MANY_REQUESTS.value: {"model": Problem, "description": "Rate limited"},
    },
)
def complete_upload(upload_id: UUID, request: Request, portal: Completer) -> UploadCompleted:
    """The file is in storage: check it and queue the scan (`checking`), or refuse it
    (`file_rejected`: not the size or type declared)."""
    return UploadCompleted(state=uploads.complete(portal, upload_id, request_meta(request)))


@portal_router.delete(
    "/uploads/{upload_id}",
    status_code=HTTPStatus.NO_CONTENT,
    response_class=Response,
    responses=_UPLOAD_ERRORS,
)
def delete_upload(upload_id: UUID, request: Request, portal: Portal) -> None:
    """Remove one of the client's own uploads while its item is not accepted."""
    uploads.delete(portal, upload_id, request_meta(request))


@portal_router.post("/items/{item_id}/not-applicable", responses=_UPLOAD_ERRORS)
def propose_not_applicable(
    item_id: UUID, body: NotApplicableIn, request: Request, portal: Portal
) -> PortalView:
    """I don't have this: the item goes to staff as proposed not applicable, with the note."""
    return service.propose_not_applicable(portal, item_id, body.note, request_meta(request))
