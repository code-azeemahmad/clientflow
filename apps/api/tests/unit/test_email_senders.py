"""SMTP and Resend adapters: what goes on the wire and how failures are classified."""

import http.client
import json
import smtplib
from dataclasses import replace
from email.message import EmailMessage as MimeMessage
from typing import Any, ClassVar

import pytest

from app.core.config import get_settings
from app.integrations.email import get_email_sender
from app.integrations.email.base import (
    EmailError,
    EmailMessage,
    EmailQuotaError,
    EmailRejectedError,
    format_sender,
    list_unsubscribe,
)
from app.integrations.email.fake import FakeEmailSender
from app.integrations.email.resend import ResendEmailSender
from app.integrations.email.smtp import SmtpEmailSender

LINK = "https://app.example/verify-email?token=raw-token-value"
MESSAGE = EmailMessage(
    sender="ClientFlow <no-reply@example.com>",
    to="jane@example.com",
    subject="Confirm your email",
    text=f"Open {LINK}",
    html=f'<a href="{LINK}">Confirm</a>',
    idempotency_key="task-123",
)


class StubSmtp:
    """Stands in for `smtplib.SMTP`: records the message or raises `failure`."""

    sent: ClassVar[list[MimeMessage]] = []
    failure: ClassVar[Exception | None] = None

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.address = (host, port)
        self.timeout = timeout

    def __enter__(self) -> StubSmtp:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def send_message(self, message: MimeMessage) -> None:
        if StubSmtp.failure is not None:
            raise StubSmtp.failure
        StubSmtp.sent.append(message)


@pytest.fixture
def stub_smtp(monkeypatch: pytest.MonkeyPatch) -> type[StubSmtp]:
    StubSmtp.sent = []
    StubSmtp.failure = None
    monkeypatch.setattr(smtplib, "SMTP", StubSmtp)
    return StubSmtp


def test_an_encoded_word_cannot_decode_into_a_header(stub_smtp: type[StubSmtp]) -> None:
    link = "=?utf-8?b?aHR0cDovL2V2aWwuY29t?="  # http://evil.com
    message = replace(
        MESSAGE,
        sender=format_sender(f"{link} at Firm", "no-reply@example.com"),
        subject=f"Documents needed: {link}",
        reply_to="staff@example.com",
    )

    SmtpEmailSender("mailpit", 1025).send(message)

    [sent] = stub_smtp.sent
    assert "evil.com" not in str(sent["From"]) + str(sent["Subject"])
    assert sent["Reply-To"] == "staff@example.com"


def test_resend_passes_the_reply_address(stub_https: type[StubHttps]) -> None:
    ResendEmailSender("re_test_key").send(replace(MESSAGE, reply_to="staff@example.com"))

    [request] = stub_https.requests
    assert json.loads(request["body"])["reply_to"] == "staff@example.com"


def test_both_adapters_send_the_unsubscribe_address(
    stub_smtp: type[StubSmtp], stub_https: type[StubHttps]
) -> None:
    header = list_unsubscribe(f"jo+{'x' * 60}@example.com", "VAT & more\r\nBcc: a@b.test, Q1 2027")
    message = replace(MESSAGE, unsubscribe=header)

    SmtpEmailSender("mailpit", 1025).send(message)
    ResendEmailSender("re_test_key").send(message)

    assert header.startswith("<mailto:jo%2Bxxx")
    assert "?subject=Stop%20reminders%3A%20VAT%20%26%20more%0D%0ABcc%3A%20a%40b.test" in header
    # As sent: on one line, or mail apps do not recognise it.
    assert f"List-Unsubscribe: {header}\n" in stub_smtp.sent[0].as_string()
    assert json.loads(stub_https.requests[0]["body"])["headers"] == {"List-Unsubscribe": header}


def test_smtp_sends_text_and_html_alternatives(stub_smtp: type[StubSmtp]) -> None:
    SmtpEmailSender("mailpit", 1025).send(MESSAGE)

    [sent] = stub_smtp.sent
    assert sent["To"] == "jane@example.com"
    assert sent["From"] == "ClientFlow <no-reply@example.com>"
    assert sent["Subject"] == "Confirm your email"
    assert sent["Message-ID"]
    assert sent["Date"]
    assert [part.get_content_type() for part in sent.iter_parts()] == ["text/plain", "text/html"]


@pytest.mark.parametrize(
    ("failure", "transient"),
    [
        (ConnectionRefusedError(), True),
        (TimeoutError(), True),
        (smtplib.SMTPServerDisconnected("gone"), True),
        (smtplib.SMTPDataError(451, b"try later jane@example.com"), True),
        (smtplib.SMTPDataError(554, b"rejected jane@example.com"), False),
        (smtplib.SMTPRecipientsRefused({"jane@example.com": (550, b"no such user")}), False),
        (smtplib.SMTPRecipientsRefused({"jane@example.com": (450, b"greylisted")}), True),
    ],
)
def test_smtp_classifies_failures(
    stub_smtp: type[StubSmtp], failure: Exception, transient: bool
) -> None:
    stub_smtp.failure = failure

    with pytest.raises(EmailError) as caught:
        SmtpEmailSender("mailpit", 1025).send(MESSAGE)

    assert isinstance(caught.value, EmailRejectedError) is not transient
    assert "jane@" not in str(caught.value)
    assert caught.value.__suppress_context__


class StubResponse:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    def read(self, amount: int = -1) -> bytes:
        return self._body if amount < 0 else self._body[:amount]


class StubHttps:
    """Stands in for `http.client.HTTPSConnection`."""

    requests: ClassVar[list[dict[str, Any]]] = []
    status: ClassVar[int] = 200
    body: ClassVar[bytes] = b'{"id": "em_1"}'
    failure: ClassVar[Exception | None] = None

    def __init__(self, host: str, timeout: float) -> None:
        self.host = host
        self.timeout = timeout

    def request(self, method: str, path: str, body: bytes, headers: dict[str, str]) -> None:
        if StubHttps.failure is not None:
            raise StubHttps.failure
        StubHttps.requests.append(
            {"host": self.host, "method": method, "path": path, "body": body, "headers": headers}
        )

    def getresponse(self) -> StubResponse:
        return StubResponse(StubHttps.status, StubHttps.body)

    def close(self) -> None:
        return None


@pytest.fixture
def stub_https(monkeypatch: pytest.MonkeyPatch) -> type[StubHttps]:
    StubHttps.requests = []
    StubHttps.status = 200
    StubHttps.body = b'{"id": "em_1"}'
    StubHttps.failure = None
    monkeypatch.setattr(http.client, "HTTPSConnection", StubHttps)
    return StubHttps


def test_resend_posts_the_message_with_required_headers(stub_https: type[StubHttps]) -> None:
    ResendEmailSender("re_test_key").send(MESSAGE)

    [request] = stub_https.requests
    assert (request["host"], request["method"], request["path"]) == (
        "api.resend.com",
        "POST",
        "/emails",
    )
    assert request["headers"]["Authorization"] == "Bearer re_test_key"
    assert request["headers"]["User-Agent"]  # Resend answers 403 without one
    assert request["headers"]["Content-Type"] == "application/json"
    assert request["headers"]["Idempotency-Key"] == "task-123"
    assert json.loads(request["body"]) == {
        "from": "ClientFlow <no-reply@example.com>",
        "to": ["jane@example.com"],
        "subject": "Confirm your email",
        "text": MESSAGE.text,
        "html": MESSAGE.html,
    }


@pytest.mark.parametrize(
    ("status", "name", "transient"),
    [
        (429, "rate_limit_exceeded", True),
        (429, "daily_quota_exceeded", False),
        (429, "something_new", True),
        (408, "request_timeout", True),
        (429, "monthly_quota_exceeded", False),
        (409, "concurrent_idempotent_requests", True),
        (409, "resource_locked", True),
        (409, "invalid_idempotent_request", False),
        (500, "application_error", True),
        (503, "service_unavailable", True),
        (401, "validation_error", False),
        (422, "missing_required_field", False),
    ],
)
def test_resend_classifies_error_responses(
    stub_https: type[StubHttps], status: int, name: str, transient: bool
) -> None:
    stub_https.status = status
    stub_https.body = json.dumps({"name": name, "message": "for jane@example.com"}).encode()

    with pytest.raises(EmailError) as caught:
        ResendEmailSender("re_test_key").send(MESSAGE)

    assert isinstance(caught.value, EmailRejectedError) is not transient
    assert str(status) in str(caught.value)
    assert name in str(caught.value)
    assert "jane@" not in str(caught.value)


@pytest.mark.parametrize(
    ("name", "worth_waiting"), [("daily_quota_exceeded", True), ("monthly_quota_exceeded", False)]
)
def test_resend_tells_a_daily_quota_apart(
    stub_https: type[StubHttps], name: str, worth_waiting: bool
) -> None:
    stub_https.status = 429
    stub_https.body = json.dumps({"name": name}).encode()

    with pytest.raises(EmailRejectedError) as caught:
        ResendEmailSender("re_test_key").send(MESSAGE)

    assert isinstance(caught.value, EmailQuotaError) is worth_waiting


@pytest.mark.parametrize("body", [b"<html>bad gateway</html>", b'["x"]', b'{"name": "a b\\nc"}'])
def test_resend_never_echoes_an_unexpected_error_body(
    stub_https: type[StubHttps], body: bytes
) -> None:
    stub_https.status = 502
    stub_https.body = body

    with pytest.raises(EmailError) as caught:
        ResendEmailSender("re_test_key").send(MESSAGE)

    assert str(caught.value) == "resend returned 502 (unknown)"


def test_resend_throttled_by_a_proxy_is_transient(stub_https: type[StubHttps]) -> None:
    stub_https.status = 429
    stub_https.body = b"<html>slow down</html>"

    with pytest.raises(EmailError) as caught:
        ResendEmailSender("re_test_key").send(MESSAGE)

    assert not isinstance(caught.value, EmailRejectedError)


def test_resend_never_echoes_a_malformed_api_key(stub_https: type[StubHttps]) -> None:
    stub_https.failure = ValueError("Invalid header value b'Bearer re_test_key\\n'")

    with pytest.raises(EmailRejectedError) as caught:
        ResendEmailSender("re_test_key\n").send(MESSAGE)

    assert "re_test_key" not in str(caught.value)
    assert caught.value.__suppress_context__


def test_smtp_never_echoes_a_message_it_cannot_encode(stub_smtp: type[StubSmtp]) -> None:
    broken = replace(MESSAGE, text=f"{LINK} \ud800")

    with pytest.raises(EmailRejectedError) as caught:
        SmtpEmailSender("mailpit", 1025).send(broken)

    assert "raw-token-value" not in str(caught.value)
    assert caught.value.__suppress_context__


def test_resend_network_failure_is_transient(stub_https: type[StubHttps]) -> None:
    stub_https.failure = TimeoutError()

    with pytest.raises(EmailError) as caught:
        ResendEmailSender("re_test_key").send(MESSAGE)

    assert not isinstance(caught.value, EmailRejectedError)


def test_fake_sender_records_messages() -> None:
    sender = FakeEmailSender()

    sender.send(MESSAGE)

    assert sender.sent == [MESSAGE]


def test_message_repr_hides_body_and_recipient() -> None:
    assert "raw-token-value" not in repr(MESSAGE)
    assert "jane@" not in repr(MESSAGE)


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, FakeEmailSender),
        ({"EMAIL_BACKEND": "smtp", "SMTP_HOST": "mailpit"}, SmtpEmailSender),
        (
            {
                "EMAIL_BACKEND": "resend",
                "RESEND_API_KEY": "re_test_key",
                "EMAIL_FROM_DOMAIN": "mail.example.com",
            },
            ResendEmailSender,
        ),
    ],
)
def test_factory_picks_the_configured_adapter(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], expected: type
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()

    assert isinstance(get_email_sender(), expected)
