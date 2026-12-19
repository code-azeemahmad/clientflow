"""HTTP layer of the auth endpoints (docs/api.md §4 "Auth")."""

from http import HTTPStatus
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response

from app.core.cookies import PORTAL, SESSION, cookie_name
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
from app.modules.auth import mfa, password_reset, service, sessions
from app.modules.auth.schemas import (
    ForgotPasswordRequest,
    LoginRequest,
    LoginResponse,
    MeResponse,
    MfaCodeRequest,
    MfaEnrollResponse,
    MfaVerifyResponse,
    ResetPasswordRequest,
    SignupRequest,
    VerifyEmailRequest,
)
from app.modules.auth.sessions import StaffContext
from app.modules.firms import members
from app.modules.firms.schemas import AcceptInviteRequest

_PUBLIC_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.FORBIDDEN.value: {"model": Problem, "description": "CSRF check failed"},
    HTTPStatus.TOO_MANY_REQUESTS.value: {"model": Problem, "description": "Rate limited"},
    HTTPStatus.SERVICE_UNAVAILABLE.value: {"model": Problem, "description": "Unavailable"},
}

_UNAUTHENTICATED: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNAUTHORIZED.value: {"model": Problem, "description": "Not signed in"},
}

_MFA_ERRORS: dict[int | str, dict[str, Any]] = _UNAUTHENTICATED | {
    HTTPStatus.CONFLICT.value: {"model": Problem, "description": "Wrong MFA state"},
}
_MFA_LIMIT = Depends(rate_limit("auth.mfa", "30/15m"))  # per IP, on top of the account limit

auth_router = APIRouter(prefix="/auth", tags=["auth"], responses=_PUBLIC_ERRORS)


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        cookie_name(SESSION),
        token,
        max_age=int(sessions.ABSOLUTE_LIFETIME.total_seconds()),
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


@auth_router.get("/csrf", status_code=HTTPStatus.NO_CONTENT, response_class=Response)
def csrf(response: Response) -> None:
    """Set the CSRF cookie that every state-changing request must echo."""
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
        previous_token=request.cookies.get(cookie_name(SESSION)),
        portal_token=request.cookies.get(cookie_name(PORTAL)),
    )
    _set_session_cookie(response, result.token)
    set_csrf_cookie(response)
    return LoginResponse(mfa_enrolled=result.mfa_enrolled)


@auth_router.post("/mfa/enroll", responses=_MFA_ERRORS, dependencies=[_MFA_LIMIT])
def mfa_enroll(
    response: Response, staff: Annotated[StaffContext, Depends(current_session)]
) -> MfaEnrollResponse:
    """Start TOTP enrolment: the `otpauth://` URI and its QR code."""
    response.headers["Cache-Control"] = "no-store"  # carries the secret
    return mfa.enroll(staff)


@auth_router.post("/mfa/verify", responses=_MFA_ERRORS, dependencies=[_MFA_LIMIT])
def mfa_verify(
    body: MfaCodeRequest,
    request: Request,
    response: Response,
    staff: Annotated[StaffContext, Depends(current_session)],
) -> MfaVerifyResponse:
    """Pass MFA with a TOTP code; the first time also returns the recovery codes."""
    result = mfa.verify(staff, body.code, request_meta(request))
    _set_session_cookie(response, result.token)
    set_csrf_cookie(response)
    response.headers["Cache-Control"] = "no-store"
    return MfaVerifyResponse(recovery_codes=result.recovery_codes)


@auth_router.post(
    "/mfa/recover",
    status_code=HTTPStatus.NO_CONTENT,
    response_class=Response,
    responses=_MFA_ERRORS,
    dependencies=[_MFA_LIMIT],
)
def mfa_recover(
    body: MfaCodeRequest,
    request: Request,
    response: Response,
    staff: Annotated[StaffContext, Depends(current_session)],
) -> None:
    """Pass MFA with a single-use recovery code."""
    result = mfa.recover(staff, body.code, request_meta(request))
    _set_session_cookie(response, result.token)
    set_csrf_cookie(response)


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
    """Revoke this session. Works before MFA too, so nobody is stuck on that step. The CSRF
    token is replaced too, so the next person on this browser does not inherit it."""
    login_service.log_out(staff, request_meta(request))
    # Same attributes as when it was set (a Secure deletion also works on http://localhost).
    response.delete_cookie(
        cookie_name(SESSION), path="/", secure=True, httponly=True, samesite="lax"
    )
    set_csrf_cookie(response)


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


@auth_router.post(
    "/password/forgot",
    status_code=HTTPStatus.ACCEPTED,
    response_class=Response,
    dependencies=[Depends(rate_limit("auth.password_forgot", "5/h"))],
)
def forgot_password(body: ForgotPasswordRequest, request: Request) -> None:
    """Email a password reset link. Answers 202 whether or not the address has an account."""
    password_reset.request_reset(body.email, request_meta(request))


@auth_router.post(
    "/password/reset",
    status_code=HTTPStatus.NO_CONTENT,
    response_class=Response,
    dependencies=[Depends(rate_limit("auth.password_reset", "20/h"))],
)
def reset_password(body: ResetPasswordRequest, request: Request) -> None:
    """Set a new password with the token from the reset link; ends every session."""
    password_reset.reset_password(
        body.token, body.new_password.get_secret_value(), request_meta(request)
    )


@auth_router.post(
    "/invites/accept",
    status_code=HTTPStatus.NO_CONTENT,
    response_class=Response,
    responses={
        HTTPStatus.CONFLICT.value: {"model": Problem, "description": "Address has an account"},
        HTTPStatus.PAYMENT_REQUIRED.value: {"model": Problem, "description": "No free seats"},
    },
    dependencies=[Depends(rate_limit("auth.invite_accept", "20/h"))],
)
def accept_invite(body: AcceptInviteRequest, request: Request) -> None:
    """Join a firm with the token from an invitation; creates the account. Does not sign in."""
    members.accept_invite(
        body.token, body.full_name, body.password.get_secret_value(), request_meta(request)
    )
