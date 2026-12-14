"""RFC 9457 problem details for every error response (docs/api.md §2).

Services raise the domain exceptions below (never `HTTPException`); one set of handlers
turns them, request validation errors and framework HTTP errors into
`application/problem+json` with `code` and `request_id`. Unexpected exceptions become a
generic 500 in `app.core.middleware` without leaking details.
"""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any, ClassVar

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_context import current_request_id

log = structlog.get_logger()

PROBLEM_CONTENT_TYPE = "application/problem+json"
_MAX_ERROR_TEXT = 200
# Custom validators (`ValueError`/`assert`) may interpolate the input into their message.
_OPAQUE_ERROR_TYPES = frozenset({"value_error", "assertion_error"})
_OPAQUE_ERROR_MESSAGE = "Invalid value."
# Request-parameter sources FastAPI prefixes to `loc`; the client sees only the field path.
_LOCATION_PREFIXES = frozenset({"body", "query", "path", "header", "cookie"})
_HTTP_STATUS_CODES = {
    HTTPStatus.UNAUTHORIZED: "unauthenticated",
    HTTPStatus.FORBIDDEN: "forbidden",
    HTTPStatus.NOT_FOUND: "not_found",
    HTTPStatus.METHOD_NOT_ALLOWED: "method_not_allowed",
    HTTPStatus.TOO_MANY_REQUESTS: "rate_limited",
}


class FieldError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    code: str
    message: str


class Problem(BaseModel):
    """The error body of every non-2xx response."""

    model_config = ConfigDict(extra="forbid")

    type: str
    title: str
    status: int
    code: str
    detail: str
    request_id: str
    errors: list[FieldError] | None = None
    limit: int | None = None


# Documented on every route (FastAPI `responses=`) so the generated client knows the shape;
# `install_problem_openapi` moves them to `application/problem+json`. Listing 422 also replaces
# FastAPI's default `HTTPValidationError` schema, never returned here.
PROBLEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNPROCESSABLE_CONTENT.value: {"model": Problem, "description": "Validation failed"},
    HTTPStatus.INTERNAL_SERVER_ERROR.value: {"model": Problem, "description": "Unexpected error"},
}


# --- domain exceptions ------------------------------------------------------------------------


class DomainError(Exception):
    """Base for errors with a stable API `code`. `detail` is shown to the client."""

    status: ClassVar[HTTPStatus] = HTTPStatus.BAD_REQUEST
    code: ClassVar[str] = "bad_request"
    default_detail: ClassVar[str] = "The request could not be processed."

    def __init__(self, detail: str | None = None) -> None:
        self.detail = detail or self.default_detail
        super().__init__(self.detail)

    def extra(self) -> dict[str, Any]:
        """Additional problem members (e.g. `errors`, `limit`)."""
        return {}

    def headers(self) -> dict[str, str]:
        return {}

    def to_spec(self) -> ProblemSpec:
        return ProblemSpec(self.status, self.code, self.detail, self.extra(), self.headers())


class ValidationFailedError(DomainError):
    status = HTTPStatus.UNPROCESSABLE_CONTENT
    code = "validation_failed"
    default_detail = "One or more fields are invalid."

    def __init__(self, errors: Sequence[FieldError], detail: str | None = None) -> None:
        super().__init__(detail)
        self.errors = list(errors)

    def extra(self) -> dict[str, Any]:
        return {"errors": [error.model_dump() for error in self.errors]}


class UnauthenticatedError(DomainError):
    status = HTTPStatus.UNAUTHORIZED
    code = "unauthenticated"
    default_detail = "Sign in to continue."


class MfaRequiredError(DomainError):
    status = HTTPStatus.UNAUTHORIZED
    code = "mfa_required"
    default_detail = "Two-factor verification is required."


class CsrfFailedError(DomainError):
    status = HTTPStatus.FORBIDDEN
    code = "csrf_failed"
    default_detail = "The security token is missing or invalid. Reload the page and retry."


class ForbiddenError(DomainError):
    status = HTTPStatus.FORBIDDEN
    code = "forbidden"
    default_detail = "You do not have permission to do this."


class NotFoundError(DomainError):
    """Missing **or belonging to another tenant**: both look identical to the client."""

    status = HTTPStatus.NOT_FOUND
    code = "not_found"
    default_detail = "The resource does not exist."


class ConflictError(DomainError):
    status = HTTPStatus.CONFLICT
    code = "conflict"
    default_detail = "The request conflicts with the current state."


class PlanLimitExceededError(DomainError):
    status = HTTPStatus.PAYMENT_REQUIRED
    code = "plan_limit_exceeded"
    default_detail = "Your plan limit has been reached."

    def __init__(self, limit: int, detail: str | None = None) -> None:
        super().__init__(detail)
        self.limit = limit

    def extra(self) -> dict[str, Any]:
        return {"limit": self.limit}


class RateLimitedError(DomainError):
    status = HTTPStatus.TOO_MANY_REQUESTS
    code = "rate_limited"
    default_detail = "Too many requests. Try again later."

    def __init__(self, retry_after_seconds: int, detail: str | None = None) -> None:
        super().__init__(detail)
        self.retry_after_seconds = max(1, retry_after_seconds)

    def headers(self) -> dict[str, str]:
        return {"Retry-After": str(self.retry_after_seconds)}


class UpstreamUnavailableError(DomainError):
    status = HTTPStatus.SERVICE_UNAVAILABLE
    code = "upstream_unavailable"
    default_detail = "A required service is temporarily unavailable. Try again shortly."


# --- responses --------------------------------------------------------------------------------


@dataclass(frozen=True)
class ProblemSpec:
    status: HTTPStatus
    code: str
    detail: str
    extra: dict[str, Any] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)


def problem_response(base_url: str, spec: ProblemSpec) -> JSONResponse:
    """`application/problem+json` for `spec`, stamped with the current request id."""
    problem = Problem(
        type=f"{base_url.rstrip('/')}/errors/{spec.code}",
        title=spec.status.phrase,
        status=spec.status.value,
        code=spec.code,
        detail=spec.detail,
        request_id=current_request_id(),
        **spec.extra,
    )
    return JSONResponse(
        problem.model_dump(exclude_none=True),
        status_code=spec.status.value,
        headers=spec.headers or None,
        media_type=PROBLEM_CONTENT_TYPE,
    )


def _base_url(request: Request) -> str:
    return str(request.app.state.settings.app_base_url)


def _field_error(error: dict[str, Any]) -> FieldError:
    location = [str(part) for part in error.get("loc", ())]
    if location and location[0] in _LOCATION_PREFIXES:
        location = location[1:]
    code = str(error.get("type", "invalid"))
    message = str(error.get("msg", _OPAQUE_ERROR_MESSAGE))
    return FieldError(
        field=(".".join(location) or "body")[:_MAX_ERROR_TEXT],
        code=code[:_MAX_ERROR_TEXT],
        message=_OPAQUE_ERROR_MESSAGE if code in _OPAQUE_ERROR_TYPES else message[:_MAX_ERROR_TEXT],
    )


def _field_errors(exc: RequestValidationError) -> list[FieldError]:
    """Pydantic errors -> `errors[]`. Only location, type and message: never the input."""
    return [_field_error(error) for error in exc.errors()]


def _http_status(status_code: int) -> HTTPStatus:
    """Nonstandard codes (e.g. 499) map to the generic 4xx/5xx status."""
    try:
        return HTTPStatus(status_code)
    except ValueError:
        server_error = status_code >= HTTPStatus.INTERNAL_SERVER_ERROR
        return HTTPStatus.INTERNAL_SERVER_ERROR if server_error else HTTPStatus.BAD_REQUEST


async def _domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, DomainError):  # registered for DomainError only
        raise exc
    return problem_response(_base_url(request), exc.to_spec())


async def _validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        raise exc
    failed = ValidationFailedError(_field_errors(exc))
    return problem_response(_base_url(request), failed.to_spec())


async def _http_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):
        raise exc
    status = _http_status(exc.status_code)
    if status >= HTTPStatus.INTERNAL_SERVER_ERROR:
        log.error("http_error", status=exc.status_code, path=request.url.path)
    spec = ProblemSpec(
        status,
        _HTTP_STATUS_CODES.get(status, "http_error"),
        status.description or status.phrase,
        headers=dict(exc.headers or {}),
    )
    return problem_response(_base_url(request), spec)


def _problem_media_types(schema: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Every response `content` map in an OpenAPI document."""
    for path_item in schema.get("paths", {}).values():
        for operation in path_item.values():
            for response in operation.get("responses", {}).values():
                yield response.get("content", {})


def install_problem_openapi(app: FastAPI) -> None:
    """Document `Problem` responses as `application/problem+json`, the type actually sent."""
    build_openapi: Callable[[], dict[str, Any]] = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = build_openapi()
        for content in _problem_media_types(schema):
            json_body = content.get("application/json", {})
            if json_body.get("schema", {}).get("$ref", "").endswith("/Problem"):
                content[PROBLEM_CONTENT_TYPE] = content.pop("application/json")
        return schema

    app.openapi = openapi  # type: ignore[method-assign]


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    install_problem_openapi(app)
