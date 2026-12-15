"""HTTP layer of the firm, member and invite endpoints (docs/api.md §4 "Firm and members")."""

from http import HTTPStatus
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.core.deps import current_staff, rate_limit, request_meta, require_owner
from app.core.errors import Problem
from app.modules.auth.sessions import StaffContext
from app.modules.firms import firm_settings, members
from app.modules.firms.schemas import (
    FirmSettings,
    FirmSettingsUpdate,
    InviteList,
    InviteRequest,
    InviteResponse,
    MemberList,
)

_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNAUTHORIZED.value: {"model": Problem, "description": "Not signed in"},
    HTTPStatus.FORBIDDEN.value: {"model": Problem, "description": "Not allowed or CSRF failed"},
}
_OWNER_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.NOT_FOUND.value: {"model": Problem, "description": "No such member or invitation"},
    HTTPStatus.CONFLICT.value: {"model": Problem, "description": "Conflicts with current state"},
    HTTPStatus.PAYMENT_REQUIRED.value: {"model": Problem, "description": "No free seats"},
    HTTPStatus.TOO_MANY_REQUESTS.value: {"model": Problem, "description": "Rate limited"},
}

firm_router = APIRouter(prefix="/firm", tags=["firm"], responses=_ERRORS)

Staff = Annotated[StaffContext, Depends(current_staff)]
Owner = Annotated[StaffContext, Depends(require_owner)]


@firm_router.get("")
def get_firm_settings(staff: Staff) -> FirmSettings:
    """The firm's settings."""
    return firm_settings.read_settings(staff)


@firm_router.patch("")
def update_firm_settings(body: FirmSettingsUpdate, request: Request, owner: Owner) -> FirmSettings:
    """Change some settings (owner only); fields left out are kept."""
    return firm_settings.update_settings(owner, body, request_meta(request))


@firm_router.get("/members")
def list_members(response: Response, staff: Staff) -> MemberList:
    """Everyone in the firm, oldest member first."""
    response.headers["Cache-Control"] = "no-store"  # names and email addresses
    return members.list_members(staff)


@firm_router.post(
    "/invites",
    status_code=HTTPStatus.CREATED,
    responses=_OWNER_ERRORS,
    dependencies=[Depends(rate_limit("firm.invites_ip", "30/h"))],
)
def invite_member(body: InviteRequest, request: Request, owner: Owner) -> InviteResponse:
    """Email an invitation (owner only); pending invitations take a seat."""
    return members.invite(owner, body, request_meta(request))


@firm_router.get("/invites")
def list_invites(response: Response, owner: Owner) -> InviteList:
    """Pending invitations, oldest first (owner only)."""
    response.headers["Cache-Control"] = "no-store"  # email addresses
    return members.list_invites(owner)


@firm_router.delete(
    "/invites/{invite_id}",
    status_code=HTTPStatus.NO_CONTENT,
    response_class=Response,
    responses=_OWNER_ERRORS,
)
def cancel_invite(invite_id: UUID, request: Request, owner: Owner) -> None:
    """Cancel a pending invitation and free its seat (owner only)."""
    members.cancel_invite(owner, invite_id, request_meta(request))


@firm_router.delete(
    "/members/{user_id}",
    status_code=HTTPStatus.NO_CONTENT,
    response_class=Response,
    responses=_OWNER_ERRORS,
)
def remove_member(user_id: UUID, request: Request, owner: Owner) -> None:
    """Remove a member and end their sessions in this firm (owner only)."""
    members.remove_member(owner, user_id, request_meta(request))
