"""The current request id (a contextvar, so it follows the request across sync threadpool
calls and into logs). Set by `app.core.middleware.RequestContextMiddleware`."""

import ipaddress
import re
import unicodedata
from contextvars import ContextVar, Token
from dataclasses import dataclass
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


# --- client metadata for audit events -----------------------------------------------------------

MAX_USER_AGENT_LENGTH = 512  # matches the CHECK on sessions/audit_events.user_agent
# Control, format (bidi overrides, zero-width) and line/paragraph separator characters: they
# can spoof text in the audit UI or break line-based exports.
_STRIPPED_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})


def strip_control_characters(text: str) -> str:
    """Drop control, format (bidi, zero-width), surrogate and line-separator characters."""
    return "".join(c for c in text if unicodedata.category(c) not in _STRIPPED_CATEGORIES)


def _normalise_ip(ip: str | None) -> str | None:
    if not ip:
        return None
    try:
        return str(ipaddress.ip_address(ip))
    except ValueError:
        return None  # e.g. the test client's "testclient"


def _normalise_user_agent(user_agent: str | None) -> str | None:
    if not user_agent:
        return None
    return strip_control_characters(user_agent).strip()[:MAX_USER_AGENT_LENGTH] or None


@dataclass(frozen=True)
class RequestMeta:
    """Client IP and user agent as stored on audit events and sessions.

    Normalised on construction: an invalid IP becomes None, the user agent loses control
    characters and is cut to 512 characters, so inserts never trip the column CHECKs.
    """

    ip: str | None = None
    user_agent: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ip", _normalise_ip(self.ip))
        object.__setattr__(self, "user_agent", _normalise_user_agent(self.user_agent))
