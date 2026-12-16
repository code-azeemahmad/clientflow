"""Names of the session and CSRF cookies (docs/security.md §5).

Served over https (always in production, see config), the names carry the `__Host-` prefix:
the browser then only accepts the cookie when it is Secure, has `Path=/` and no `Domain`, so
nothing on a neighbouring subdomain can plant or overwrite it. Only the prefixed name is
accepted there; a plain one is ignored. Over plain http (`next dev` on localhost) the prefix
is left out because browsers do not all accept it on localhost.
"""

from app.core.config import get_settings

SESSION = "cf_session"
CSRF = "cf_csrf"
PORTAL = "cf_portal"  # client portal session or staff preview (FR-PORT-02)
_HOST_PREFIX = "__Host-"


def cookie_name(base: str) -> str:
    """`base`, with the `__Host-` prefix when the app is served over https."""
    return _HOST_PREFIX + base if get_settings().app_base_url.scheme == "https" else base
