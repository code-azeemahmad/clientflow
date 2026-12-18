"""The cached dashboard summary and its invalidation.

Kept apart from `service.py` so the request and item services can invalidate the summary
without importing the dashboard query (which imports them).
"""

from collections.abc import Callable
from functools import wraps
from typing import Concatenate, Protocol
from uuid import UUID

from app.core import cache

SUMMARY_KEY = "dashboard.summary"
SUMMARY_TTL_SECONDS = 30


class _FirmContext(Protocol):
    @property
    def firm_id(self) -> UUID: ...


def invalidate_summary(firm_id: UUID) -> None:
    cache.invalidate(SUMMARY_KEY, firm_id=firm_id)


def invalidates_summary[C: _FirmContext, **P, R](
    fn: Callable[Concatenate[C, P], R],
) -> Callable[Concatenate[C, P], R]:
    """Drop the firm's cached summary once `fn(staff, ...)` has returned.

    The first argument must be the staff context, passed positionally. Writes without one
    (portal, workers, send) call `invalidate_summary(firm_id)` after their commit instead.

    The service commits when its `tenant_session` block exits, so this runs after the commit: a
    reader cannot cache the old counts again after the drop unless its query started before
    the commit (then the entry is stale for at most the TTL). A failed write changes nothing
    and keeps the entry.
    """

    @wraps(fn)
    def wrapper(staff: C, /, *args: P.args, **kwargs: P.kwargs) -> R:
        result = fn(staff, *args, **kwargs)
        invalidate_summary(staff.firm_id)
        return result

    return wrapper
