"""Sliding-window rate limits in Valkey (docs/api.md §5). No FastAPI: services call `enforce`.

Each bucket is a sorted set of the hits it allowed in the last window, scored by Valkey's own
clock in ms (`TIME`, one clock for every API worker). A Lua script prunes, counts and records
the hit atomically, so concurrent workers cannot overshoot. Refused hits are not recorded: a
client that keeps hammering is let in again as soon as its oldest allowed hit leaves the window.

The route dependency lives in `app/core/deps.py` (`rate_limit(...)`); services call
`enforce(scope, rate, identity(...))` when the identity needs the parsed body (IP + email on
login). When a request is checked against several scopes, enforce the wider one first (per IP
before per IP + email) so refused requests do not also use up the narrower bucket, or use
`enforce_all`, which records the hit in every bucket or in none.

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
from collections.abc import Sequence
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

# KEYS: buckets; ARGV: member, now_ms ('' → Valkey TIME; tests pass a value), then window_ms and
# limit of each bucket. Returns {0, 0} when every bucket has room (the hit is recorded in all of
# them), else {n, retry_after_ms}: bucket n is the last to have room again, and nothing is
# recorded. Valkey replicates script effects, so reading TIME before writing is allowed.
_SLIDING_WINDOW_LUA = """
local now = tonumber(ARGV[2])
if now == nil then
  local t = redis.call('TIME')
  now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
end
local full, wait = 0, 0
for i, key in ipairs(KEYS) do
  local window, limit = tonumber(ARGV[2 * i + 1]), tonumber(ARGV[2 * i + 2])
  redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
  local count = redis.call('ZCARD', key)
  if count >= limit then
    -- The hit that must leave for count to drop below limit (count can exceed limit after a
    -- limit was lowered on deploy).
    local entry = redis.call('ZRANGE', key, count - limit, count - limit, 'WITHSCORES')
    local left = tonumber(entry[2]) + window - now
    if full == 0 or left > wait then full, wait = i, left end
  end
end
if full == 0 then
  for i, key in ipairs(KEYS) do
    redis.call('ZADD', key, now, ARGV[1])
    redis.call('PEXPIRE', key, tonumber(ARGV[2 * i + 1]))
  end
end
return {full, wait}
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
    refused_by: str | None = None  # the scope whose bucket has room again last


@dataclass(frozen=True)
class Check:
    scope: str
    rate: Rate
    identity_value: str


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
    return hit_all(client, [Check(scope, rate, identity_value)], now_ms=now_ms)


def hit_all(
    client: redis.Redis, checks: Sequence[Check], *, now_ms: int | None = None
) -> RateDecision:
    """Record one hit in every bucket, or in none when one of them is full."""
    script = client.register_script(_SLIDING_WINDOW_LUA)
    refused, retry_ms = script(
        keys=[bucket_key(check.scope, check.identity_value) for check in checks],
        args=[
            uuid.uuid4().hex,
            "" if now_ms is None else str(now_ms),
            *(value for check in checks for value in (check.rate.window_ms, check.rate.limit)),
        ],
    )
    if not refused:
        return RateDecision(allowed=True)
    return RateDecision(
        allowed=False,
        retry_after_seconds=max(1, math.ceil(int(retry_ms) / 1000)),
        refused_by=checks[int(refused) - 1].scope,
    )


def enforce(scope: str, rate: Rate, identity_value: str, *, fail_open: bool = False) -> None:
    """Count a hit; raise `RateLimitedError` (429) over the limit.

    Valkey unreachable: 503 `UpstreamUnavailableError`, or let the request through when
    `fail_open` (logged either way).
    """
    enforce_all([Check(scope, rate, identity_value)], fail_open=fail_open)


def enforce_all(checks: Sequence[Check], *, fail_open: bool = False) -> None:
    """`enforce` for several buckets at once: a refusal uses up none of them."""
    try:
        decision = hit_all(get_valkey(), checks)
    except (redis.RedisError, ValkeyNotConfiguredError) as exc:
        log.error(
            "rate_limit_unavailable",
            scope=checks[0].scope,
            fail_open=fail_open,
            error_type=type(exc).__name__,
        )
        if fail_open:
            return
        raise UpstreamUnavailableError from None
    if not decision.allowed:
        log.info(
            "rate_limited", scope=decision.refused_by, retry_after=decision.retry_after_seconds
        )
        raise RateLimitedError(decision.retry_after_seconds)
