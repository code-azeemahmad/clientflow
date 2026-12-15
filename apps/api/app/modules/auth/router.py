"""HTTP layer of the auth endpoints (docs/api.md §4 "Auth")."""

from http import HTTPStatus
from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from app.core.deps import rate_limit, request_meta
from app.core.errors import Problem
from app.modules.auth import service
from app.modules.auth.schemas import SignupRequest, VerifyEmailRequest

_PUBLIC_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.TOO_MANY_REQUESTS.value: {"model": Problem, "description": "Rate limited"},
    HTTPStatus.SERVICE_UNAVAILABLE.value: {"model": Problem, "description": "Unavailable"},
}

auth_router = APIRouter(prefix="/auth", tags=["auth"], responses=_PUBLIC_ERRORS)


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
