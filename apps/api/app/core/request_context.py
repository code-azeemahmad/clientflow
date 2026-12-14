"""The current request id (a contextvar, so it follows the request across sync threadpool
calls and into logs). Set by `app.core.middleware.RequestContextMiddleware`."""

import re
from contextvars import ContextVar, Token
from uuid import uuid7

REQUEST_ID_HEADER = "X-Request-ID"
# Accept an upstream id (Nginx `$request_id`, or a caller's) only if it is short and plain,
# so it cannot inject log lines or headers.
_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9._:-]{8,128}")
_NO_REQUEST = "-"

_request_id: ContextVar[str] = ContextVar("request_id", default=_NO_REQUEST)


def new_request_id() -> str:
    """`req_` + a UUIDv7 (time-ordered, so ids sort by arrival)."""
    return f"req_{uuid7().hex}"


def accept_request_id(incoming: str | None) -> str:
    """The incoming id if it is well-formed, otherwise a fresh one."""
    if incoming and _VALID_REQUEST_ID.fullmatch(incoming):
        return incoming
    return new_request_id()


def current_request_id() -> str:
    return _request_id.get()


def set_request_id(request_id: str) -> Token[str]:
    """Set for the current context; returns a token for `reset_request_id`."""
    return _request_id.set(request_id)


def reset_request_id(token: Token[str]) -> None:
    _request_id.reset(token)
