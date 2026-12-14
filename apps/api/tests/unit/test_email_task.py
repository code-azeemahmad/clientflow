"""The `emails.send_auth_email` task: retries, expiry and what a published message reveals."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from celery import signals
from celery.contrib.testing.mocks import task_message_from_sig
from celery.exceptions import Retry
from kombu.exceptions import OperationalError

from app.integrations.email.base import EmailError, EmailMessage, EmailRejectedError
from app.integrations.email.fake import FakeEmailSender
from app.modules.auth import emails as auth_emails
from app.modules.auth.emails import TOKEN_LIFETIMES, AuthEmailKind
from app.workers.celery_app import celery_app
from app.workers.tasks.emails import enqueue_auth_email, send_auth_email

LINK = "http://localhost:3000/verify-email?token=raw-token-value"
ARGS = ("reset_password", "jane@example.com", {"link": LINK})


class FlakySender(FakeEmailSender):
    """Fails the first `failures` sends with `error`."""

    def __init__(self, failures: int, error: type[EmailError] = EmailError) -> None:
        super().__init__()
        self.attempts: list[str | None] = []
        self._failures = failures
        self._error = error

    def send(self, message: EmailMessage) -> None:
        self.attempts.append(message.idempotency_key)
        if len(self.attempts) <= self._failures:
            raise self._error("provider said no")
        super().send(message)


@pytest.fixture
def eager(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(celery_app.conf, "task_always_eager", True)


def _use(monkeypatch: pytest.MonkeyPatch, sender: FlakySender) -> FlakySender:
    monkeypatch.setattr(auth_emails, "get_email_sender", lambda: sender)
    return sender


@pytest.mark.usefixtures("eager")
def test_task_sends_the_email(monkeypatch: pytest.MonkeyPatch) -> None:
    sender = _use(monkeypatch, FlakySender(failures=0))

    enqueue_auth_email(AuthEmailKind.RESET_PASSWORD, "jane@example.com", {"link": LINK})

    [message] = sender.sent
    assert message.to == "jane@example.com"
    assert message.idempotency_key


def test_transient_failures_are_retried_with_the_same_idempotency_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sender = _use(monkeypatch, FlakySender(failures=2))

    send_auth_email.apply(args=ARGS)  # runs the retries in-process

    assert len(sender.attempts) == 3
    assert len(set(sender.attempts)) == 1
    assert len(sender.sent) == 1


def test_gives_up_after_five_retries_with_exponential_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sender = _use(monkeypatch, FlakySender(failures=99))
    delays: list[float] = []
    original = send_auth_email.retry

    def recording_retry(*args: Any, **kwargs: Any) -> Any:
        delays.append(kwargs["countdown"])
        return original(*args, **kwargs)

    monkeypatch.setattr(send_auth_email, "retry", recording_retry)

    result = send_auth_email.apply(args=ARGS)

    assert isinstance(result.result, EmailError)
    assert len(sender.attempts) == 6
    assert delays[:5] == [10, 20, 40, 80, 160]


def test_rejected_messages_are_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    sender = _use(monkeypatch, FlakySender(failures=99, error=EmailRejectedError))

    result = send_auth_email.apply(args=ARGS)

    assert isinstance(result.result, EmailRejectedError)
    assert len(sender.attempts) == 1


@pytest.fixture
def published() -> Iterator[list[dict[str, Any]]]:
    """Headers and body of every message published to the (in-memory) broker."""
    messages: list[dict[str, Any]] = []

    def capture(headers: dict[str, Any], body: Any, **kwargs: Any) -> None:
        messages.append({"headers": dict(headers), "body": body, **kwargs})

    signals.before_task_publish.connect(capture, weak=False)
    yield messages
    signals.before_task_publish.disconnect(capture)


def _assert_args_hidden(headers: dict[str, Any]) -> None:
    visible = json.dumps([headers["argsrepr"], headers["kwargsrepr"]])
    assert "raw-token-value" not in visible
    assert "jane@" not in visible


@pytest.mark.parametrize("kind", list(AuthEmailKind))
def test_published_message_expires_with_the_link_and_hides_args_from_reprs(
    published: list[dict[str, Any]], kind: AuthEmailKind
) -> None:
    before = datetime.now(UTC)

    assert enqueue_auth_email(kind, "jane@example.com", {"link": LINK}) is True

    [message] = published
    assert message["routing_key"] == "emails"
    expires = datetime.fromisoformat(message["headers"]["expires"])
    assert abs(expires - before - TOKEN_LIFETIMES[kind]) < timedelta(seconds=30)
    _assert_args_hidden(message["headers"])


def test_inspect_never_shows_the_arguments() -> None:
    """`celery inspect active/reserved/scheduled/query_task` all report `Request.info()`."""
    message = task_message_from_sig(celery_app, send_auth_email.s(*ARGS))
    request = send_auth_email.Request(message, app=celery_app, task=send_auth_email)

    for info in (request.info(), request.info(safe=False)):
        assert "raw-token-value" not in repr(info)
        assert "jane@" not in repr(info)


def test_unreachable_broker_is_reported_without_raising(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def unreachable(*args: Any, **kwargs: Any) -> None:
        raise OperationalError("Error connecting to redis://:hunter2@valkey:6379")

    monkeypatch.setattr(send_auth_email, "apply_async", unreachable)

    queued = enqueue_auth_email(AuthEmailKind.RESET_PASSWORD, "jane@example.com", {"link": LINK})

    assert queued is False
    output = capsys.readouterr().out
    assert "auth_email_enqueue_failed" in output
    assert "hunter2" not in output
    assert "jane@" not in output


def test_retried_message_still_hides_args(published: list[dict[str, Any]]) -> None:
    send_auth_email.push_request(
        id="task-1", args=list(ARGS), kwargs={}, called_directly=False, retries=0
    )
    try:
        with pytest.raises(Retry):
            send_auth_email.retry(countdown=10)
    finally:
        send_auth_email.pop_request()

    [message] = published
    _assert_args_hidden(message["headers"])
