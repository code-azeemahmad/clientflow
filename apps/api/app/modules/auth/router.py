"""HTTP layer of the auth endpoints (docs/api.md §4 "Auth")."""

from http import HTTPStatus
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response

from app.core.csrf import set_csrf_cookie
from app.core.deps import (
    client_ip,
    current_session,
    current_staff,
    rate_limit,
    request_meta,
)
from app.core.errors import Problem
from app.modules.auth import login as login_service
from app.modules.auth import service, sessions
from app.modules.auth.schemas import (
    LoginRequest,
    LoginResponse,
    MeResponse,
    SignupRequest,
    VerifyEmailRequest,
)
from app.modules.auth.sessions import StaffContext

_PUBLIC_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.FORBIDDEN.value: {"model": Problem, "description": "CSRF check failed"},
    HTTPStatus.TOO_MANY_REQUESTS.value: {"model": Problem, "description": "Rate limited"},
    HTTPStatus.SERVICE_UNAVAILABLE.value: {"model": Problem, "description": "Unavailable"},
}

_UNAUTHENTICATED: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNAUTHORIZED.value: {"model": Problem, "description": "Not signed in"},
}

auth_router = APIRouter(prefix="/auth", tags=["auth"], responses=_PUBLIC_ERRORS)


@auth_router.get("/csrf", status_code=HTTPStatus.NO_CONTENT, response_class=Response)
def csrf(response: Response) -> None:
    """Set the `cf_csrf` cookie that every state-changing request must echo."""
    set_csrf_cookie(response)


@auth_router.post(
    "/login",
    responses=_UNAUTHENTICATED,
    dependencies=[Depends(rate_limit("auth.login", "50/15m"))],
)
def login(body: LoginRequest, request: Request, response: Response) -> LoginResponse:
    """Password step: opens a session that still has to pass MFA."""
    result = login_service.log_in(
        body,
        request_meta(request),
        client=client_ip(request),
        previous_token=request.cookies.get(sessions.SESSION_COOKIE),
    )
    response.set_cookie(
        sessions.SESSION_COOKIE,
        result.token,
        max_age=int(sessions.ABSOLUTE_LIFETIME.total_seconds()),
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    set_csrf_cookie(response)
    return LoginResponse(mfa_enrolled=result.mfa_enrolled)


@auth_router.post(
    "/logout",
    status_code=HTTPStatus.NO_CONTENT,
    response_class=Response,
    responses=_UNAUTHENTICATED,
)
def logout(
    request: Request,
    response: Response,
    staff: Annotated[StaffContext, Depends(current_session)],
) -> None:
    """Revoke this session. Works before MFA too, so nobody is stuck on that step."""
    login_service.log_out(staff, request_meta(request))
    response.delete_cookie(
        sessions.SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="lax"
    )


@auth_router.get("/me", responses=_UNAUTHENTICATED)
def me(response: Response, staff: Annotated[StaffContext, Depends(current_staff)]) -> MeResponse:
    """The signed-in user, their firm, role, plan and usage."""
    response.headers["Cache-Control"] = "no-store"
    return service.describe_me(staff)


@auth_router.post(
    "/signup",
    status_code=HTTPStatus.ACCEPTED,
    response_class=Response,
    dependencies=[Depends(rate_limit("auth.signup", "5/h"))],
)
def signup(body: SignupRequest, request: Request) -> None:
    """Create a firm and its owner and email a verification link.

    Answers 202 whether or not the address already has an account.
    """
    service.sign_up(body, request_meta(request))


@auth_router.post(
    "/verify-email",
    status_code=HTTPStatus.NO_CONTENT,
    response_class=Response,
    dependencies=[Depends(rate_limit("auth.verify_email", "20/h"))],
)
def verify_email(body: VerifyEmailRequest, request: Request) -> None:
    """Confirm an email address with the token from the verification link and the password."""
    service.verify_email(body.token, body.password.get_secret_value(), request_meta(request))
