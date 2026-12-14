"""Sliding-window rate limits in Valkey (docs/api.md §5). No FastAPI: services call `enforce`.

Each bucket is a sorted set of the hits it allowed in the last window, scored by Valkey's own
clock in ms (`TIME`, one clock for every API worker). A Lua script prunes, counts and records
the hit atomically, so concurrent workers cannot overshoot. Refused hits are not recorded: a
client that keeps hammering is let in again as soon as its oldest allowed hit leaves the window.

The route dependency lives in `app/core/deps.py` (`rate_limit(...)`); services call
`enforce(scope, rate, identity(...))` when the identity needs the parsed body (IP + email on
login). When a request is checked against several scopes, enforce the wider one first (per IP
before per IP + email) so refused requests do not also use up the narrower bucket.

Identities are keyed by HMAC-SHA256 under a key derived from `SECRET_KEY`, so a copy of Valkey
reveals no IP or email (plain SHA-256 of an IPv4 address is reversible by brute force).

Failure mode: **closed** by default — Valkey unreachable → 503 `upstream_unavailable`, because
these limits guard authentication and abuse-prone endpoints. `fail_open=True` is for limits that
only shape traffic (the default per-session API limit), so a Valkey outage cannot take the whole
API down.
"""

import hashlib
import hmac
import json
import math
import re
import uuid
from dataclasses import dataclass

import redis
import structlog

from app.core.config import get_settings
from app.core.errors import RateLimitedError, UpstreamUnavailableError
from app.core.valkey import ValkeyNotConfiguredError, get_valkey

log = structlog.get_logger()

KEY_PREFIX = "rl"
MAX_LIMIT = 100_000
MAX_WINDOW_SECONDS = 7 * 24 * 3600
# Only local/test may run without SECRET_KEY (production requires it, config.py).
_DEV_HMAC_SEED = b"clientflow-local-ratelimit"

_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86_400}
_RATE_PATTERN = re.compile(r"^(?P<limit>[1-9]\d{0,5})/(?P<count>[1-9]\d{0,3})?(?P<unit>[smhd])$")
_SCOPE_PATTERN = re.compile(r"^[a-z][a-z0-9_.]{0,63}$")

# KEYS[1] bucket; ARGV: window_ms, limit, member, now_ms ('' → Valkey TIME; tests pass a value).
# Returns {1, 0} when the hit is allowed, {0, retry_after_ms} when it is refused. Valkey
# replicates script effects, so reading TIME before writing is allowed.
_SLIDING_WINDOW_LUA = """
local window = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
local now = tonumber(ARGV[4])
if now == nil then
  local t = redis.call('TIME')
  now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
end
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window)
local count = redis.call('ZCARD', KEYS[1])
if count < limit then
  redis.call('ZADD', KEYS[1], now, ARGV[3])
  redis.call('PEXPIRE', KEYS[1], window)
  return {1, 0}
end
-- The hit that must leave for count to drop below limit (count can exceed limit after a
-- limit was lowered on deploy).
local entry = redis.call('ZRANGE', KEYS[1], count - limit, count - limit, 'WITHSCORES')
return {0, tonumber(entry[2]) + window - now}
"""


@dataclass(frozen=True)
class Rate:
    limit: int
    window_seconds: int

    @property
    def window_ms(self) -> int:
        return self.window_seconds * 1000


@dataclass(frozen=True)
class RateDecision:
    allowed: bool
    retry_after_seconds: int = 0


def parse_rate(rate: str) -> Rate:
    """`"10/15m"` → 10 hits per 15 minutes. Units: s, m, h, d; the count defaults to 1."""
    match = _RATE_PATTERN.fullmatch(rate)
    if match is None:
        raise ValueError(f"Invalid rate {rate!r}; expected e.g. '10/15m' or '300/m'")
    limit = int(match["limit"])
    window_seconds = int(match["count"] or 1) * _UNIT_SECONDS[match["unit"]]
    if limit > MAX_LIMIT or window_seconds > MAX_WINDOW_SECONDS:
        raise ValueError(f"The rate {rate!r} is out of range")
    return Rate(limit=limit, window_seconds=window_seconds)


def validate_scope(scope: str) -> str:
    if _SCOPE_PATTERN.fullmatch(scope) is None:
        raise ValueError(f"Invalid rate-limit scope {scope!r}")
    return scope


def identity(*parts: str) -> str:
    """One unambiguous identity from several parts, each trimmed and case-folded.

    `identity(ip, email)` gives the same bucket for `Ana@Example.com ` and `ana@example.com`,
    and no part can contain the separator of another (JSON encoding).
    """
    if not parts:
        raise ValueError("identity() needs at least one part")
    normalised = [part.strip().casefold() for part in parts]
    return json.dumps(normalised, ensure_ascii=False, separators=(",", ":"))


def _hmac_key() -> bytes:
    secret = get_settings().secret_key
    seed = secret.get_secret_value().encode() if secret is not None else _DEV_HMAC_SEED
    return hmac.new(seed, b"clientflow:ratelimit:v1", hashlib.sha256).digest()


def bucket_key(scope: str, identity_value: str) -> str:
    digest = hmac.new(_hmac_key(), identity_value.encode(), hashlib.sha256).hexdigest()
    return f"{KEY_PREFIX}:{validate_scope(scope)}:{digest}"


def hit(
    client: redis.Redis,
    scope: str,
    rate: Rate,
    identity_value: str,
    *,
    now_ms: int | None = None,
) -> RateDecision:
    """Record one hit in `scope` if the window has room. Raises `redis.RedisError`.

    `now_ms` overrides Valkey's clock (tests only).
    """
    now_arg = "" if now_ms is None else str(now_ms)
    script = client.register_script(_SLIDING_WINDOW_LUA)
    allowed, retry_ms = script(
        keys=[bucket_key(scope, identity_value)],
        args=[rate.window_ms, rate.limit, uuid.uuid4().hex, now_arg],
    )
    if allowed:
        return RateDecision(allowed=True)
    return RateDecision(allowed=False, retry_after_seconds=max(1, math.ceil(int(retry_ms) / 1000)))


def enforce(scope: str, rate: Rate, identity_value: str, *, fail_open: bool = False) -> None:
    """Count a hit; raise `RateLimitedError` (429) over the limit.

    Valkey unreachable: 503 `UpstreamUnavailableError`, or let the request through when
    `fail_open` (logged either way).
    """
    try:
        decision = hit(get_valkey(), scope, rate, identity_value)
    except (redis.RedisError, ValkeyNotConfiguredError) as exc:
        log.error(
            "rate_limit_unavailable",
            scope=scope,
            fail_open=fail_open,
            error_type=type(exc).__name__,
        )
        if fail_open:
            return
        raise UpstreamUnavailableError from None
    if not decision.allowed:
        log.info("rate_limited", scope=scope, retry_after=decision.retry_after_seconds)
        raise RateLimitedError(decision.retry_after_seconds)
