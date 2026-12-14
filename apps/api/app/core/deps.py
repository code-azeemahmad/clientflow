"""FastAPI dependencies shared by routers (rate limits now; `current_staff` etc. in P2)."""

import ipaddress
from collections.abc import Callable

from fastapi import Request

from app.core.ratelimit import enforce, parse_rate, validate_scope
from app.core.request_context import RequestMeta

UNKNOWN_CLIENT = "unknown"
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
