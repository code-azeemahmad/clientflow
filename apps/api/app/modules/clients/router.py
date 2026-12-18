"""HTTP layer of the client endpoints (docs/api.md "Clients")."""

from http import HTTPStatus
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.deps import current_staff, firm_write_limit, request_meta
from app.core.errors import Problem
from app.core.plans import CLIENT_WRITE_RATE
from app.modules.auth.sessions import StaffContext
from app.modules.clients import service
from app.modules.clients.schemas import (
    ArchiveRequest,
    ClientCreate,
    ClientListQuery,
    ClientOut,
    ClientPage,
    ClientUpdate,
    ClientWorkspace,
)

_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNAUTHORIZED.value: {"model": Problem, "description": "Not signed in"},
    HTTPStatus.FORBIDDEN.value: {"model": Problem, "description": "Not allowed or CSRF failed"},
}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    HTTPStatus.NOT_FOUND.value: {"model": Problem, "description": "No such client"},
}
_CONFLICT: dict[int | str, dict[str, Any]] = {
    HTTPStatus.CONFLICT.value: {"model": Problem, "description": "Conflicts with current state"},
}


def _no_store(response: Response) -> None:
    """Every response carries names, emails and notes of the firm's clients."""
    response.headers["Cache-Control"] = "no-store"


clients_router = APIRouter(
    prefix="/clients", tags=["clients"], responses=_ERRORS, dependencies=[Depends(_no_store)]
)

Staff = Annotated[StaffContext, Depends(current_staff)]
# Writes also count against a per-firm rate (they write audit rows the app cannot delete).
Writer = Annotated[StaffContext, Depends(firm_write_limit("clients.write", CLIENT_WRITE_RATE))]


@clients_router.get("")
def list_clients(query: Annotated[ClientListQuery, Query()], staff: Staff) -> ClientPage:
    """Live clients (or archived ones) by name; `q` matches part of the name or email."""
    return service.list_clients(
        staff, q=query.q, archived=query.archived, cursor=query.cursor, limit=query.limit
    )


@clients_router.post("", status_code=HTTPStatus.CREATED, responses=_CONFLICT)
def create_client(body: ClientCreate, staff: Writer) -> ClientOut:
    """Add a client; `409 client_email_taken` if a live client already uses the email."""
    return service.create_client(staff, body)


@clients_router.get("/{client_id}", responses=_NOT_FOUND)
def get_client(client_id: UUID, staff: Staff) -> ClientWorkspace:
    """The client and all their requests, newest first."""
    return service.get_workspace(staff, client_id)


@clients_router.patch("/{client_id}", responses=_NOT_FOUND | _CONFLICT)
def update_client(
    client_id: UUID, body: ClientUpdate, request: Request, staff: Writer
) -> ClientOut:
    """Change some fields; `null` clears phone, external ref and notes. An email change is
    audited."""
    return service.update_client(staff, client_id, body, request_meta(request))


@clients_router.post("/{client_id}/archive", responses=_NOT_FOUND | _CONFLICT)
def archive_client(
    client_id: UUID, request: Request, staff: Writer, body: ArchiveRequest | None = None
) -> ClientOut:
    """Archive (audited); `409 client_has_open_requests` unless `cancel_open_requests` is
    true. The body may be left out (nothing is cancelled)."""
    cancel = body.cancel_open_requests if body else False
    return service.archive_client(
        staff, client_id, cancel_open_requests=cancel, request_meta=request_meta(request)
    )
