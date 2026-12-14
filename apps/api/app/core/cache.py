"""Short-TTL JSON cache in Valkey.

`get_or_set(key, ttl, fn, firm_id=...)` returns the cached value or computes, stores and returns
`fn()`. `firm_id` is a required keyword: pass the firm of the **authenticated context** for
tenant data (the entry is stored under that firm only) or `None` for data shared by all tenants.
A hit skips RLS, so never take the firm id from a path or body parameter.

Values go through JSON on hits and misses alike (tuples come back as lists, dict keys as
strings; datetimes must be strings), so the result never depends on the cache state.

Rules: never cache secrets, tokens, document contents or anything that decides access
(memberships, sessions, plan gates): invalidation is best effort. Never put tokens or personal
data in keys. Concurrent misses all run `fn()` (no stampede lock; fine for short TTLs).

The cache is an optimisation and fails **open**: if Valkey is unreachable or holds a corrupt
entry, `fn()` runs and the error is logged.
"""

import json
import re
from collections.abc import Callable
from datetime import timedelta
from typing import cast
from uuid import UUID

import redis
import structlog

from app.core.valkey import ValkeyNotConfiguredError, get_valkey

log = structlog.get_logger()

KEY_PREFIX = "cache"
GLOBAL_NAMESPACE = "global"
MAX_TTL_SECONDS = 3600
_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_.:-]{0,149}$")
_VALKEY_ERRORS = (redis.RedisError, ValkeyNotConfiguredError)


def _storage_key(key: str, firm_id: UUID | None) -> str:
    if _KEY_PATTERN.fullmatch(key) is None:
        raise ValueError(f"Invalid cache key {key!r}")
    namespace = GLOBAL_NAMESPACE if firm_id is None else f"firm:{firm_id}"
    return f"{KEY_PREFIX}:{namespace}:{key}"


def _ttl_seconds(ttl: int | timedelta) -> int:
    seconds = int(ttl.total_seconds()) if isinstance(ttl, timedelta) else ttl
    if not 1 <= seconds <= MAX_TTL_SECONDS:
        raise ValueError(f"Cache TTL must be 1..{MAX_TTL_SECONDS} seconds")
    return seconds


def _log_failure(event: str, operation: str, exc: Exception | None = None) -> None:
    # Never log keys: they may carry ids a caller should not have put there.
    error_type = type(exc).__name__ if exc is not None else None
    log.warning(event, operation=operation, error_type=error_type)


def _read(storage_key: str) -> tuple[bool, object]:
    """(hit, value). Any failure counts as a miss."""
    try:
        raw = get_valkey().get(storage_key)
    except _VALKEY_ERRORS as exc:
        _log_failure("cache_unavailable", "get", exc)
        return False, None
    if raw is None:
        return False, None
    try:
        return True, json.loads(cast(bytes, raw))
    except ValueError:
        _log_failure("cache_corrupt_entry", "get")
        return False, None


def _write(storage_key: str, ttl_seconds: int, payload: str) -> None:
    try:
        get_valkey().set(storage_key, payload, ex=ttl_seconds)
    except _VALKEY_ERRORS as exc:
        _log_failure("cache_unavailable", "set", exc)


def get_or_set[T](
    key: str,
    ttl: int | timedelta,
    fn: Callable[[], T],
    *,
    firm_id: UUID | None,
) -> T:
    """Cached `fn()` under `key` for `ttl` (seconds or timedelta, at most an hour)."""
    storage_key = _storage_key(key, firm_id)
    ttl_seconds = _ttl_seconds(ttl)
    found, cached = _read(storage_key)
    if found:
        return cast(T, cached)
    # Serialise before writing: a non-JSON value is a programming error and must raise.
    payload = json.dumps(fn(), separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    _write(storage_key, ttl_seconds, payload)
    return cast(T, json.loads(payload))


def invalidate(*keys: str, firm_id: UUID | None) -> None:
    """Drop entries after the data behind them changes. Failures are logged, not raised."""
    if not keys:
        return
    storage_keys = [_storage_key(key, firm_id) for key in keys]
    try:
        get_valkey().delete(*storage_keys)
    except _VALKEY_ERRORS as exc:
        _log_failure("cache_unavailable", "delete", exc)
