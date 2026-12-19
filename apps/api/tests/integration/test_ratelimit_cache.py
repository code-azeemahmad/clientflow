"""Rate limits and cache against a real Valkey 9 (docs/api.md §5)."""

import json
import threading
from collections.abc import Iterator
from typing import Annotated
from uuid import uuid4

import pytest
import redis
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from app.core import cache
from app.core.config import Settings
from app.core.deps import rate_limit
from app.core.errors import RateLimitedError, UpstreamUnavailableError
from app.core.ratelimit import (
    Check,
    Rate,
    bucket_key,
    enforce,
    hit,
    hit_all,
    identity,
    parse_rate,
)
from app.main import create_app

T0 = 1_800_000_000_000  # a fixed "now" in ms

# --- sliding window ---------------------------------------------------------------------------


def test_allows_up_to_limit_then_refuses_with_retry_after(valkey_client: redis.Redis) -> None:
    rate = Rate(limit=3, window_seconds=60)

    decisions = [hit(valkey_client, "t", rate, "ip", now_ms=T0 + i * 1000) for i in range(4)]

    assert [d.allowed for d in decisions] == [True, True, True, False]
    # The oldest hit (T0) leaves the window at T0 + 60 s; now is T0 + 3 s.
    assert decisions[3].retry_after_seconds == 57


def test_window_slides_as_old_hits_expire(valkey_client: redis.Redis) -> None:
    rate = Rate(limit=2, window_seconds=10)
    hit(valkey_client, "t", rate, "ip", now_ms=T0)
    hit(valkey_client, "t", rate, "ip", now_ms=T0 + 5_000)

    assert not hit(valkey_client, "t", rate, "ip", now_ms=T0 + 9_999).allowed
    assert hit(valkey_client, "t", rate, "ip", now_ms=T0 + 10_000).allowed  # T0 slid out
    assert not hit(valkey_client, "t", rate, "ip", now_ms=T0 + 10_001).allowed


def test_refused_hits_are_not_recorded(valkey_client: redis.Redis) -> None:
    rate = Rate(limit=1, window_seconds=10)
    hit(valkey_client, "t", rate, "ip", now_ms=T0)
    for offset in range(1_000, 10_000, 1_000):
        assert not hit(valkey_client, "t", rate, "ip", now_ms=T0 + offset).allowed

    assert valkey_client.zcard(bucket_key("t", "ip")) == 1
    assert hit(valkey_client, "t", rate, "ip", now_ms=T0 + 10_000).allowed


def test_retry_after_rounds_up_to_at_least_one_second(valkey_client: redis.Redis) -> None:
    rate = Rate(limit=1, window_seconds=1)
    hit(valkey_client, "t", rate, "ip", now_ms=T0)

    assert hit(valkey_client, "t", rate, "ip", now_ms=T0 + 999).retry_after_seconds == 1
    assert hit(valkey_client, "t", rate, "ip", now_ms=T0 + 1).retry_after_seconds == 1


def test_retry_after_is_right_after_the_limit_is_lowered(valkey_client: redis.Redis) -> None:
    wide = Rate(limit=5, window_seconds=60)
    for i in range(5):
        hit(valkey_client, "t", wide, "ip", now_ms=T0 + i * 1000)

    # 5 hits in the bucket, new limit 2: the hit at T0 + 3 s must leave first (at T0 + 63 s).
    refused = hit(valkey_client, "t", Rate(limit=2, window_seconds=60), "ip", now_ms=T0 + 10_000)

    assert refused.retry_after_seconds == 53


def test_uses_valkey_clock_by_default(valkey_client: redis.Redis) -> None:
    rate = Rate(limit=1, window_seconds=60)
    assert hit(valkey_client, "t", rate, "ip").allowed

    ((_, score),) = valkey_client.zrange(bucket_key("t", "ip"), 0, 0, withscores=True)
    seconds, micros = valkey_client.time()
    assert abs(score - (seconds * 1000 + micros // 1000)) < 5_000
    assert not hit(valkey_client, "t", rate, "ip").allowed


def test_identities_and_scopes_are_isolated(valkey_client: redis.Redis) -> None:
    rate = Rate(limit=1, window_seconds=60)

    assert hit(valkey_client, "login", rate, "a", now_ms=T0).allowed
    assert hit(valkey_client, "login", rate, "b", now_ms=T0).allowed
    assert hit(valkey_client, "signup", rate, "a", now_ms=T0).allowed
    assert not hit(valkey_client, "login", rate, "a", now_ms=T0).allowed


def test_buckets_expire_and_store_no_raw_identity(valkey_client: redis.Redis) -> None:
    hit(valkey_client, "login", Rate(limit=5, window_seconds=900), "203.0.113.7", now_ms=T0)

    keys = [key.decode() for key in valkey_client.keys("*")]
    assert keys == [bucket_key("login", "203.0.113.7")]
    assert "203.0.113.7" not in keys[0]
    assert 0 < valkey_client.pttl(keys[0]) <= 900_000


def test_concurrent_hits_never_exceed_the_limit(valkey_client: redis.Redis, valkey: str) -> None:
    rate = Rate(limit=10, window_seconds=60)
    results: list[bool] = []
    lock = threading.Lock()

    def worker() -> None:
        client = redis.Redis.from_url(valkey)
        try:
            for _ in range(10):
                allowed = hit(client, "t", rate, "ip").allowed
                with lock:
                    results.append(allowed)
        finally:
            client.close()

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(results) == 50
    assert results.count(True) == 10


def test_several_buckets_record_a_hit_in_all_or_none(valkey_client: redis.Redis) -> None:
    wide, narrow = Rate(limit=2, window_seconds=60), Rate(limit=1, window_seconds=10)
    checks = [Check("firm", wide, "f"), Check("address", narrow, "a")]
    assert hit_all(valkey_client, checks, now_ms=T0).allowed

    refused = hit_all(valkey_client, checks, now_ms=T0 + 1_000)

    assert (refused.allowed, refused.refused_by, refused.retry_after_seconds) == (
        False,
        "address",
        9,
    )
    # The refusal left the firm's second hit: both full now, and the longer wait counts.
    assert hit(valkey_client, "firm", wide, "f", now_ms=T0 + 2_000).allowed
    both = hit_all(valkey_client, checks, now_ms=T0 + 3_000)
    assert (both.refused_by, both.retry_after_seconds) == ("firm", 57)


# --- enforce ----------------------------------------------------------------------------------


def test_enforce_raises_rate_limited_over_limit(valkey_client: redis.Redis) -> None:
    rate = parse_rate("2/m")
    enforce("login", rate, identity("203.0.113.7", "ana@example.com"))
    enforce("login", rate, identity("203.0.113.7", " Ana@Example.com"))

    with pytest.raises(RateLimitedError) as caught:
        enforce("login", rate, identity("203.0.113.7", "ANA@example.com "))

    assert 1 <= caught.value.retry_after_seconds <= 60
    assert caught.value.headers()["Retry-After"] == str(caught.value.retry_after_seconds)


@pytest.mark.usefixtures("unreachable_valkey")
def test_enforce_fails_closed_when_valkey_unreachable() -> None:
    with pytest.raises(UpstreamUnavailableError) as caught:
        enforce("login", parse_rate("10/m"), "ip")

    assert caught.value.__cause__ is None  # the redis error (with the URL) is not chained


@pytest.mark.usefixtures("unreachable_valkey")
def test_enforce_fail_open_lets_requests_through(capsys: pytest.CaptureFixture[str]) -> None:
    for _ in range(3):
        enforce("api", parse_rate("1/m"), "session", fail_open=True)

    assert '"rate_limit_unavailable"' in capsys.readouterr().out


def test_enforce_fails_closed_without_valkey_configured() -> None:
    with pytest.raises(UpstreamUnavailableError):
        enforce("login", parse_rate("10/m"), "ip")


# --- dependency over HTTP ---------------------------------------------------------------------


def _session_key(request: Request) -> str | None:
    return request.headers.get("X-Test-Session")


def limited() -> dict[str, str]:
    return {"status": "ok"}


def _build_app() -> FastAPI:
    app = create_app(Settings(app_env="test", app_base_url="https://app.example"))  # type: ignore[arg-type]
    per_ip = Annotated[None, Depends(rate_limit("test_ip", "2/m"))]
    per_session = Annotated[None, Depends(rate_limit("test_session", "1/m", key=_session_key))]

    def by_ip(_: per_ip) -> dict[str, str]:
        return limited()

    def by_session(_: per_session) -> dict[str, str]:
        return limited()

    app.add_api_route("/api/v1/_test/by-ip", by_ip, methods=["GET"])
    app.add_api_route("/api/v1/_test/by-session", by_session, methods=["GET"])
    return app


@pytest.fixture
def api() -> Iterator[TestClient]:
    with TestClient(_build_app(), raise_server_exceptions=False) as client:
        yield client


def test_dependency_returns_problem_429_with_retry_after(
    valkey_client: redis.Redis, api: TestClient
) -> None:
    statuses = [api.get("/api/v1/_test/by-ip").status_code for _ in range(3)]
    response = api.get("/api/v1/_test/by-ip")

    assert statuses == [200, 200, 429]
    assert response.status_code == 429
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "rate_limited"
    assert 1 <= int(response.headers["Retry-After"]) <= 60


def test_dependency_keys_by_custom_identity(valkey_client: redis.Redis, api: TestClient) -> None:
    def call(session: str | None) -> int:
        headers = {"X-Test-Session": session} if session else {}
        return api.get("/api/v1/_test/by-session", headers=headers).status_code

    assert call("s1") == 200
    assert call("s1") == 429
    assert call("s2") == 200
    # No key → limited per client IP in the same scope, never unlimited.
    assert [call(None), call(None)] == [200, 429]


@pytest.mark.usefixtures("unreachable_valkey")
def test_dependency_returns_503_when_valkey_unreachable(
    api: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    response = api.get("/api/v1/_test/by-ip")

    assert response.status_code == 503
    assert response.json()["code"] == "upstream_unavailable"
    assert "127.0.0.1:1" not in capsys.readouterr().out


# --- cache ------------------------------------------------------------------------------------


class Counter:
    def __init__(self, value: object) -> None:
        self.calls = 0
        self.value = value

    def __call__(self) -> object:
        self.calls += 1
        return self.value


def test_cache_miss_then_hit(valkey_client: redis.Redis) -> None:
    compute = Counter({"plans": ["solo", "practice"], "count": 2, "ok": True, "none": None})

    first = cache.get_or_set("plans", 60, compute, firm_id=None)
    second = cache.get_or_set("plans", 60, compute, firm_id=None)

    assert first == second == compute.value
    assert compute.calls == 1
    assert 0 < valkey_client.ttl("cache:global:plans") <= 60


def test_cache_returns_the_same_shape_on_miss_and_hit(valkey_client: redis.Redis) -> None:
    def compute() -> object:
        return {"pair": (1, 2), 3: "three"}

    miss = cache.get_or_set("shape", 60, compute, firm_id=None)
    hit_ = cache.get_or_set("shape", 60, compute, firm_id=None)

    assert miss == hit_ == {"pair": [1, 2], "3": "three"}


def test_cache_entries_are_namespaced_per_firm(valkey_client: redis.Redis) -> None:
    firm_a, firm_b = uuid4(), uuid4()
    cache.get_or_set("stats", 60, lambda: "a", firm_id=firm_a)

    assert cache.get_or_set("stats", 60, lambda: "b", firm_id=firm_b) == "b"
    assert cache.get_or_set("stats", 60, lambda: "g", firm_id=None) == "g"
    assert cache.get_or_set("stats", 60, lambda: "x", firm_id=firm_a) == "a"
    assert valkey_client.exists(f"cache:firm:{firm_a}:stats", f"cache:firm:{firm_b}:stats") == 2


def test_cache_stores_none_and_falsy_values(valkey_client: redis.Redis) -> None:
    for key, value in [("none", None), ("zero", 0), ("empty", []), ("false", False)]:
        compute = Counter(value)
        cache.get_or_set(key, 60, compute, firm_id=None)
        assert cache.get_or_set(key, 60, compute, firm_id=None) == value
        assert compute.calls == 1, key


def test_cache_invalidate_forces_recompute(valkey_client: redis.Redis) -> None:
    firm_id = uuid4()
    compute = Counter([1, 2])
    cache.get_or_set("stats", 60, compute, firm_id=firm_id)

    cache.invalidate("stats", "other", firm_id=uuid4())  # another firm: no effect
    cache.get_or_set("stats", 60, compute, firm_id=firm_id)
    cache.invalidate("stats", "other", firm_id=firm_id)
    cache.get_or_set("stats", 60, compute, firm_id=firm_id)

    assert compute.calls == 2


def test_cache_recomputes_and_repairs_corrupt_entry(valkey_client: redis.Redis) -> None:
    valkey_client.set("cache:global:k", b"{not json")

    assert cache.get_or_set("k", 60, lambda: {"a": 1}, firm_id=None) == {"a": 1}
    assert json.loads(valkey_client.get("cache:global:k") or b"") == {"a": 1}


def test_cache_rejects_non_json_values_without_storing(valkey_client: redis.Redis) -> None:
    with pytest.raises(TypeError):
        cache.get_or_set("k", 60, lambda: {"when": object()}, firm_id=None)
    with pytest.raises(ValueError, match="JSON"):
        cache.get_or_set("k", 60, lambda: float("nan"), firm_id=None)

    assert valkey_client.keys("*") == []


@pytest.mark.usefixtures("unreachable_valkey")
def test_cache_fails_open_when_valkey_unreachable() -> None:
    compute = Counter({"a": 1})

    assert cache.get_or_set("k", 60, compute, firm_id=None) == {"a": 1}
    assert cache.get_or_set("k", 60, compute, firm_id=None) == {"a": 1}
    cache.invalidate("k", firm_id=None)

    assert compute.calls == 2


def test_cache_works_without_valkey_configured() -> None:
    assert cache.get_or_set("k", 60, lambda: "v", firm_id=None) == "v"
