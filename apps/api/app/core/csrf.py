"""Double-submit CSRF protection (docs/security.md §5).

The web app reads the CSRF cookie (`cf_csrf`, `__Host-cf_csrf` over https) and echoes it in
`X-CSRF-Token`. Another site can make a browser send the cookie but cannot read it, so it cannot
produce the header. `create_app` applies `csrf_protect` to every route, so a new non-GET route
is covered without asking. Webhooks (signature-verified, no cookies) will need an exemption when
they arrive (P7).
"""

from datetime import timedelta

from fastapi import Request, Response

from app.core.cookies import CSRF, cookie_name
from app.core.errors import CsrfFailedError
from app.core.security import constant_time_equals, new_token

CSRF_HEADER = "X-CSRF-Token"
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_COOKIE_LIFETIME = timedelta(days=7)  # as long as the longest staff session


def csrf_protect(request: Request) -> None:
    """Refuse a state-changing request whose header does not repeat the cookie."""
    if request.method in _SAFE_METHODS:
        return
    cookie = request.cookies.get(cookie_name(CSRF))
    header = request.headers.get(CSRF_HEADER)
    if not cookie or not header or not constant_time_equals(cookie, header):
        raise CsrfFailedError


def set_csrf_cookie(response: Response) -> None:
    """A fresh token in a cookie the web app can read (hence no HttpOnly)."""
    token, _ = new_token()
    response.set_cookie(
        cookie_name(CSRF),
        token,
        max_age=int(_COOKIE_LIFETIME.total_seconds()),
        path="/",
        secure=True,
        httponly=False,
        samesite="lax",
    )
