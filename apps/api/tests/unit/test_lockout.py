"""Lock arithmetic in `lockout._lock`; the windows themselves are tested against Valkey."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import pytest
import redis

from app.modules.auth import lockout
from app.modules.auth.models import User


@pytest.fixture(autouse=True)
def no_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lockout, "record", lambda *_args, **_kwargs: None)


def _lock(user: User, duration: timedelta) -> None:
    lockout._lock(
        Mock(),
        uuid4(),
        user,
        duration=duration,
        reason=lockout.LockReason.MFA_WINDOW,
        request_meta=Mock(),
        now=datetime.now(UTC),
    )


def _user(**values: Any) -> User:
    return User(id=uuid4(), email="sarah@example.com", **values)


def test_a_short_lock_never_shortens_the_daily_lock() -> None:
    daily = datetime.now(UTC) + lockout.MFA_DAILY_LOCK_DURATION
    user = _user(locked_until=daily)

    _lock(user, lockout.LOCK_DURATION)

    assert user.locked_until == daily


def test_a_longer_lock_extends_a_shorter_one() -> None:
    user = _user(locked_until=datetime.now(UTC) + lockout.LOCK_DURATION)

    _lock(user, lockout.MFA_DAILY_LOCK_DURATION)

    assert user.locked_until is not None
    assert user.locked_until - datetime.now(UTC) > timedelta(hours=23)


def test_one_failure_tripping_two_15_minute_windows_is_audited_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The 10th combined failure is also the 5th wrong code: one lock, one event."""
    reasons: list[str] = []

    def record(*_args: Any, metadata: dict[str, str], **_kwargs: Any) -> None:
        reasons.append(metadata["reason"])

    monkeypatch.setattr(lockout, "record", record)
    monkeypatch.setattr(lockout, "_refused", lambda scope, *_: scope != "auth.mfa_failure_daily")
    user = _user(failed_login_count=0)

    daily = lockout.count_mfa_failure(Mock(), uuid4(), user, Mock())

    assert daily is False
    assert reasons == ["failures"]


def test_reset_windows_survives_a_valkey_outage(monkeypatch: pytest.MonkeyPatch) -> None:
    def unreachable() -> None:
        raise redis.ConnectionError("redis://:secret@valkey:6379")

    monkeypatch.setattr(lockout, "get_valkey", unreachable)

    lockout.reset_windows(uuid4())  # logs and returns
