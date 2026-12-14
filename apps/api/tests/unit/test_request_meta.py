"""RequestMeta normalisation and the request_meta dependency."""

from types import SimpleNamespace
from typing import Any

import pytest

from app.core.deps import request_meta
from app.core.request_context import MAX_USER_AGENT_LENGTH, RequestMeta


@pytest.mark.parametrize(
    ("ip", "expected"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("2001:DB8::1", "2001:db8::1"),
        ("testclient", None),
        ("", None),
        (None, None),
        ("203.0.113.7, 10.0.0.1", None),
    ],
)
def test_ip_is_validated(ip: str | None, expected: str | None) -> None:
    assert RequestMeta(ip=ip).ip == expected


@pytest.mark.parametrize(
    ("user_agent", "expected"),
    [
        ("Mozilla/5.0", "Mozilla/5.0"),
        ("  padded  ", "padded"),
        ("line\r\nbreak\x00", "linebreak"),
        ("\x01\x02", None),
        ("evil\u202eftp.exe\u2028\u2029\u200b\x85end", "evilftp.exeend"),
        ("", None),
        (None, None),
    ],
)
def test_user_agent_is_cleaned(user_agent: str | None, expected: str | None) -> None:
    assert RequestMeta(user_agent=user_agent).user_agent == expected


def test_user_agent_is_truncated() -> None:
    meta = RequestMeta(user_agent="x" * 2000)
    assert meta.user_agent == "x" * MAX_USER_AGENT_LENGTH


def _request(host: str | None, headers: dict[str, str]) -> Any:
    client = None if host is None else SimpleNamespace(host=host)
    return SimpleNamespace(client=client, headers=headers)


def test_dependency_reads_full_ip_and_user_agent() -> None:
    meta = request_meta(_request("2001:db8:1:2::9", {"user-agent": "UA"}))

    assert meta == RequestMeta(ip="2001:db8:1:2::9", user_agent="UA")


def test_dependency_without_client() -> None:
    assert request_meta(_request(None, {})) == RequestMeta()
