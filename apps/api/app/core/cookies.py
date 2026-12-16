"""Names of the session and CSRF cookies (docs/security.md §5).

Served over https (always in production, see config), the names carry the `__Host-` prefix:
the browser then only accepts the cookie when it is Secure, has `Path=/` and no `Domain`, so
nothing on a neighbouring subdomain can plant or overwrite it. Only the prefixed name is
accepted there; a plain one is ignored. Over plain http (`next dev` on localhost) the prefix
is left out because browsers do not all accept it on localhost.
"""

from datetime import timedelta

from fastapi import Response

from app.core.config import get_settings

SESSION = "cf_session"
CSRF = "cf_csrf"
PORTAL = "cf_portal"  # client portal session or staff preview (FR-PORT-02)
_HOST_PREFIX = "__Host-"


def cookie_name(base: str) -> str:
    """`base`, with the `__Host-` prefix when the app is served over https."""
    return _HOST_PREFIX + base if get_settings().app_base_url.scheme == "https" else base


def set_portal_cookie(response: Response, token: str, max_age: timedelta) -> None:
    """The client portal session (or staff preview). `max_age` is the session's absolute cap;
    the sliding expiry is enforced server-side."""
    response.set_cookie(
        cookie_name(PORTAL),
        token,
        max_age=int(max_age.total_seconds()),
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def clear_portal_cookie(response: Response) -> None:
    # Same attributes as when it was set (a Secure deletion also works on http://localhost).
    response.delete_cookie(
        cookie_name(PORTAL), path="/", secure=True, httponly=True, samesite="lax"
    )
