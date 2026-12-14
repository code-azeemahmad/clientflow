"""Pure parts of rate limiting and the cache (no Valkey)."""

import hashlib
from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app.core import cache
from app.core.config import get_settings
from app.core.deps import UNKNOWN_CLIENT, client_ip, rate_limit
from app.core.ratelimit import Rate, bucket_key, identity, parse_rate


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("10/15m", Rate(limit=10, window_seconds=900)),
        ("300/m", Rate(limit=300, window_seconds=60)),
        ("5/h", Rate(limit=5, window_seconds=3600)),
        ("5/d", Rate(limit=5, window_seconds=86_400)),
        ("1/1s", Rate(limit=1, window_seconds=1)),
        ("50/15m", Rate(limit=50, window_seconds=900)),
    ],
)
def test_parse_rate_accepts_documented_forms(text: str, expected: Rate) -> None:
    assert parse_rate(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "10",
        "10/",
        "0/m",
        "10/0m",
        "-1/m",
        "10/15x",
        "10 / m",
        "ten/m",
        "10/m ",
        "1/8d",
        "1000000/m",
    ],
)
def test_parse_rate_rejects_malformed_or_out_of_range(text: str) -> None:
    with pytest.raises(ValueError, match="rate"):
        parse_rate(text)


# --- identities and keys ----------------------------------------------------------------------


def test_identity_normalises_and_separates_parts() -> None:
    assert identity("203.0.113.7", " Ana@Example.COM ") == identity(
        "203.0.113.7", "ana@example.com"
    )
    assert identity("a|b", "c") != identity("a", "b|c")
    assert identity('a","b', "c") != identity("a", 'b","c')
    with pytest.raises(ValueError, match="part"):
        identity()


def test_bucket_key_is_keyed_hmac_not_plain_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    value = "203.0.113.7"
    key = bucket_key("login", value)

    assert key.startswith("rl:login:")
    assert value not in key
    assert hashlib.sha256(value.encode()).hexdigest() not in key
    assert key == bucket_key("login", value)
    assert key != bucket_key("signup", value)

    monkeypatch.setenv("SECRET_KEY", "s" * 64)
    get_settings.cache_clear()
    assert bucket_key("login", value) != key  # depends on SECRET_KEY


@pytest.mark.parametrize("scope", ["", "Login", "1login", "log in", "login:x", "a" * 65])
def test_invalid_scope_is_rejected_at_definition(scope: str) -> None:
    with pytest.raises(ValueError, match="scope"):
        rate_limit(scope, "10/m")


def test_invalid_rate_is_rejected_at_definition() -> None:
    with pytest.raises(ValueError, match="rate"):
        rate_limit("login", "10 per minute")


def test_dependency_names_are_distinct_per_scope() -> None:
    assert rate_limit("auth.login", "10/m").__name__ == "rate_limit_auth_login"


def _request(host: str | None) -> Any:
    return SimpleNamespace(client=None if host is None else SimpleNamespace(host=host))


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:ffff:ffff:ffff:ffff", "2001:db8:1:2::/64"),
        ("::ffff:203.0.113.7", "203.0.113.7"),
        ("testclient", "testclient"),
        ("", UNKNOWN_CLIENT),
        (None, UNKNOWN_CLIENT),
    ],
)
def test_client_ip_buckets_ipv6_by_slash_64(host: str | None, expected: str) -> None:
    assert client_ip(_request(host)) == expected


def test_client_ip_separates_different_ipv6_prefixes() -> None:
    assert client_ip(_request("2001:db8:1:2::1")) != client_ip(_request("2001:db8:1:3::1"))


# --- cache validation -------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["", " x", "a b", "a\nb", "-lead", "Upper", "k" * 151, "ü"])
def test_cache_rejects_invalid_keys(key: str) -> None:
    with pytest.raises(ValueError, match="cache key"):
        cache.get_or_set(key, 10, lambda: 1, firm_id=None)


@pytest.mark.parametrize("ttl", [0, -1, 3601, timedelta(seconds=0), timedelta(hours=2)])
def test_cache_rejects_out_of_range_ttl(ttl: int | timedelta) -> None:
    with pytest.raises(ValueError, match="TTL"):
        cache.get_or_set("k", ttl, lambda: 1, firm_id=uuid4())
