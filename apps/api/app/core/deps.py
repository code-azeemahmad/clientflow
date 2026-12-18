"""FastAPI dependencies shared by routers: rate limits, request metadata and who is calling.

Staff routes depend on `current_staff` (session and MFA) or `require_owner`; the few that must
work before MFA (MFA itself, logout) depend on `current_session`. Client portal routes depend
on `current_portal`.
"""

import ipaddress
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request

from app.core.cookies import PORTAL, SESSION, cookie_name
from app.core.errors import ForbiddenError, MfaRequiredError, UnauthenticatedError
from app.core.ratelimit import enforce, identity, parse_rate, validate_scope
from app.core.request_context import RequestMeta
from app.modules.auth import sessions
from app.modules.auth.sessions import StaffContext
from app.modules.portal import sessions as portal_sessions
from app.modules.portal.sessions import PortalContext

UNKNOWN_CLIENT = "unknown"
SESSION_RATE = parse_rate("300/m")  # every authenticated call (docs/api.md §5)
IPV6_BUCKET_PREFIX = 64  # one subscriber usually owns a whole /64


def client_ip(request: Request) -> str:
    """The client address as a rate-limit identity: IPv4 as is, IPv6 as its /64 network.

    Rotating addresses inside one IPv6 /64 must not buy fresh buckets. Uses the peer address
    uvicorn reports, which behind Nginx is the real client only when uvicorn trusts the proxy
    (`--forwarded-allow-ips`, T8). Never parse forwarding headers here: clients can forge them.
    Without a peer address (some test transports) every caller shares one bucket.
    """
    host = request.client.host if request.client else None
    if not host:
        return UNKNOWN_CLIENT
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host  # e.g. "testclient"
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        network = ipaddress.IPv6Network(f"{address}/{IPV6_BUCKET_PREFIX}", strict=False)
        return str(network)
    return str(address)


def request_meta(request: Request) -> RequestMeta:
    """Client IP (full address, unlike `client_ip`) and user agent for audit events.

    Behind Nginx the IP is the real client's only once uvicorn trusts the proxy
    (`--forwarded-allow-ips`, T8); before that every event would carry Nginx's address.
    """
    return RequestMeta(
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )


def rate_limit(
    scope: str,
    rate: str,
    *,
    key: Callable[[Request], str | None] | None = None,
    fail_open: bool = False,
) -> Callable[[Request], None]:
    """A dependency enforcing `rate` per `key(request)` (default: per client IP).

    When `key` returns `None` (e.g. no session yet) the request is limited per client IP in
    the same scope instead, never let through unlimited. Key on resolved, server-side
    identities (a session id after the session lookup), never on raw client-supplied values
    that an attacker can rotate. Scope and rate are validated at import time, so a typo fails
    at startup and not on the first request.
    """
    validate_scope(scope)
    parsed = parse_rate(rate)

    def dependency(request: Request) -> None:
        value = key(request) if key is not None else None
        bucket = f"key:{value}" if value is not None else f"ip:{client_ip(request)}"
        enforce(scope, parsed, bucket, fail_open=fail_open)

    dependency.__name__ = f"rate_limit_{scope.replace('.', '_')}"
    return dependency


def current_session(request: Request) -> StaffContext:
    """Any live session, MFA passed or not. Fails open if only the rate limiter is down."""
    token = request.cookies.get(cookie_name(SESSION))
    staff = sessions.resolve(token) if token else None
    if staff is None:
        raise UnauthenticatedError
    enforce("api.session", SESSION_RATE, identity(str(staff.session_id)), fail_open=True)
    return staff


def current_staff(staff: Annotated[StaffContext, Depends(current_session)]) -> StaffContext:
    if not staff.mfa_verified:
        raise MfaRequiredError
    return staff


def require_owner(staff: Annotated[StaffContext, Depends(current_staff)]) -> StaffContext:
    if staff.role != "owner":
        raise ForbiddenError
    return staff


def firm_write_limit(scope: str, rate: str) -> Callable[[StaffContext], StaffContext]:
    """A dependency giving the signed-in staff member, after counting a write against `rate`
    per firm (all of the firm's sessions share it). Fails open like the session limit."""
    validate_scope(scope)
    parsed = parse_rate(rate)

    def dependency(staff: Annotated[StaffContext, Depends(current_staff)]) -> StaffContext:
        enforce(scope, parsed, identity("firm", str(staff.firm_id)), fail_open=True)
        return staff

    dependency.__name__ = f"firm_write_limit_{scope.replace('.', '_')}"
    return dependency


class PortalSessionError(UnauthenticatedError):
    default_detail = "Your session has ended. Open the link from your email again."


def current_portal(request: Request) -> PortalContext:
    """The client portal session (or staff preview) behind the `cf_portal` cookie. Every
    failure gives the same `401`. Fails open if only the rate limiter is down."""
    token = request.cookies.get(cookie_name(PORTAL))
    portal = portal_sessions.resolve(token) if token else None
    if portal is None:
        raise PortalSessionError
    enforce("portal.session", SESSION_RATE, identity(str(portal.session_id)), fail_open=True)
    return portal
