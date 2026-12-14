"""The process-wide Valkey client (Redis protocol via redis-py): rate limits, cache, readiness.

Celery talks to Valkey through its own connection settings
(`app.workers.celery_app`).
"""

from functools import lru_cache

import redis

from app.core.config import get_settings

# A slow or unreachable Valkey must fail fast, not hold a request worker.
SOCKET_TIMEOUT_SECONDS = 2.0


class ValkeyNotConfiguredError(RuntimeError):
    """VALKEY_URL is unset (allowed in local/test until something needs Valkey)."""


@lru_cache(maxsize=1)
def get_valkey() -> redis.Redis:
    url = get_settings().valkey_url
    if url is None:
        raise ValkeyNotConfiguredError("VALKEY_URL is not set")
    return redis.Redis.from_url(
        url.get_secret_value(),
        socket_timeout=SOCKET_TIMEOUT_SECONDS,
        socket_connect_timeout=SOCKET_TIMEOUT_SECONDS,
        health_check_interval=30,  # re-PING idle pooled connections before reuse
    )
