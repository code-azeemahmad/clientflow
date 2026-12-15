"""The auth email service: context validation, rendering and hand-off to the sender."""

from typing import Any

import pytest

from app.core.config import get_settings
from app.integrations.email.base import EmailMessage
from app.integrations.email.fake import FakeEmailSender
from app.modules.auth import emails as auth_emails
from app.modules.auth.emails import AuthEmailKind, InvalidAuthEmailError

LINK = "http://localhost:3000/verify-email?token=abc_DEF-123&x=1"
CONTEXTS: dict[AuthEmailKind, dict[str, str]] = {
    AuthEmailKind.VERIFY_EMAIL: {"link": LINK, "firm_name": "Smith & Co"},
    AuthEmailKind.RESET_PASSWORD: {"link": LINK},
    AuthEmailKind.MEMBER_INVITE: {
        "link": LINK,
        "firm_name": "Smith & Co",
        "inviter_name": "Sarah Jones",
    },
    AuthEmailKind.ACCOUNT_EXISTS: {"link": LINK},
    AuthEmailKind.MFA_FAILURES: {"link": LINK},
}


def _send(kind: AuthEmailKind, context: dict[str, Any], to: str = "jane@example.com") -> None:
    auth_emails.send_auth_email(kind, to, context, idempotency_key="task-1", sender=SENDER)


SENDER = FakeEmailSender()


@pytest.fixture(autouse=True)
def empty_sender() -> None:
    SENDER.sent.clear()


def _only() -> EmailMessage:
    [message] = SENDER.sent
    return message


@pytest.mark.parametrize(
    ("kind", "subject", "expiry"),
    [
        (AuthEmailKind.VERIFY_EMAIL, "Confirm your email for ClientFlow", "24 hours"),
        (AuthEmailKind.RESET_PASSWORD, "Reset your ClientFlow password", "30 minutes"),
        (
            AuthEmailKind.MEMBER_INVITE,
            "Sarah Jones invited you to Smith & Co on ClientFlow",
            "7 days",
        ),
    ],
)
def test_each_kind_renders_text_and_html_with_the_link(
    kind: AuthEmailKind, subject: str, expiry: str
) -> None:
    _send(kind, CONTEXTS[kind])

    message = _only()
    assert message.to == "jane@example.com"
    assert message.subject == subject
    assert message.sender == "ClientFlow <no-reply@clientflow.local>"
    assert message.idempotency_key == "task-1"
    assert LINK in message.text  # plain text is not HTML-escaped
    assert expiry in message.text
    assert expiry in message.html
    assert 'href="http://localhost:3000/verify-email?token=abc_DEF-123&amp;x=1"' in message.html
    assert "max-width:600px" in message.html


def test_firm_name_heads_the_email_and_is_escaped_in_html_only() -> None:
    _send(
        AuthEmailKind.MEMBER_INVITE,
        CONTEXTS[AuthEmailKind.MEMBER_INVITE] | {"firm_name": "<b>Evil</b> & Co"},
    )

    message = _only()
    assert "<b>Evil</b>" not in message.html
    assert "&lt;b&gt;Evil&lt;/b&gt; &amp; Co" in message.html
    assert "<b>Evil</b> & Co" in message.text


def test_reset_email_without_a_firm_is_headed_clientflow() -> None:
    _send(AuthEmailKind.RESET_PASSWORD, CONTEXTS[AuthEmailKind.RESET_PASSWORD])

    assert ">ClientFlow</" in _only().html


def test_line_breaks_in_names_cannot_add_headers() -> None:
    _send(
        AuthEmailKind.MEMBER_INVITE,
        CONTEXTS[AuthEmailKind.MEMBER_INVITE]
        | {"inviter_name": "Eve\r\nBcc: x@evil\u202e"},  # a domain would be refused outright
    )

    assert _only().subject.startswith("Eve Bcc: x@evil invited you to ")


def test_lone_surrogates_are_removed_from_names() -> None:
    _send(
        AuthEmailKind.MEMBER_INVITE,
        CONTEXTS[AuthEmailKind.MEMBER_INVITE] | {"inviter_name": "Eve\ud800"},
    )

    assert _only().subject.startswith("Eve invited you to ")


def test_sender_uses_the_configured_domain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMAIL_FROM_DOMAIN", "mail.example.com")
    get_settings.cache_clear()

    _send(AuthEmailKind.RESET_PASSWORD, CONTEXTS[AuthEmailKind.RESET_PASSWORD])

    assert _only().sender == "ClientFlow <no-reply@mail.example.com>"


@pytest.mark.parametrize(
    "link",
    [
        "https://evil.example/verify-email?token=secret-token",
        "http://localhost:3000@evil.example/?token=secret-token",
        "http://localhost:3000.evil.example/?token=secret-token",
        "http://localhost:3000\\@evil.example/?token=secret-token",
        "javascript:alert('secret-token')",
        "/verify-email?token=secret-token",
        'http://localhost:3000/?token=secret-token"><script>',
        "http://localhost:3000/?token=secret-token\nx",
    ],
)
def test_links_must_point_at_the_app(link: str) -> None:
    with pytest.raises(InvalidAuthEmailError) as caught:
        _send(AuthEmailKind.RESET_PASSWORD, {"link": link})

    assert "secret-token" not in str(caught.value)
    assert caught.value.__suppress_context__
    assert SENDER.sent == []


@pytest.mark.parametrize(
    "context",
    [
        {},
        {"link": LINK, "unexpected": "x"},
        {"link": LINK + "a" * 2000},
    ],
)
def test_context_is_validated(context: dict[str, str]) -> None:
    with pytest.raises(InvalidAuthEmailError):
        _send(AuthEmailKind.RESET_PASSWORD, context)


@pytest.mark.parametrize("name", ["", "   ", "\u200b \u200b", "x" * 121])
def test_invite_names_are_required_and_capped(name: str) -> None:
    with pytest.raises(InvalidAuthEmailError):
        _send(
            AuthEmailKind.MEMBER_INVITE,
            CONTEXTS[AuthEmailKind.MEMBER_INVITE] | {"firm_name": name},
        )


@pytest.mark.parametrize(
    "to",
    [
        "",
        "not-an-address",
        "a@example.com, b@example.com",
        "a@example.com\r\nBcc: b@example.com",
        "Jane <jane@example.com>",
        "jane(comment)@example.com",
        "jane[1]@example.com",
        "=?utf-8?q?jane?=@example.com",
        "jane\ud800@example.com",
        "a" * 250 + "@example.com",
    ],
)
def test_recipient_must_be_a_single_address(to: str) -> None:
    with pytest.raises(InvalidAuthEmailError):
        _send(AuthEmailKind.RESET_PASSWORD, CONTEXTS[AuthEmailKind.RESET_PASSWORD], to=to)


def test_unknown_kind_is_rejected() -> None:
    with pytest.raises(InvalidAuthEmailError):
        auth_emails.send_auth_email("newsletter", "jane@example.com", {"link": LINK})


@pytest.mark.parametrize("kind", list(AuthEmailKind))
def test_every_kind_renders(kind: AuthEmailKind) -> None:
    _send(kind, CONTEXTS[kind])

    message = _only()
    assert LINK in message.text
    assert "</html>" in message.html


def test_the_verification_email_says_the_password_will_be_asked_for() -> None:
    _send(AuthEmailKind.VERIFY_EMAIL, CONTEXTS[AuthEmailKind.VERIFY_EMAIL])

    message = _only()
    assert "password you chose" in message.text
    assert "password you chose" in message.html


def test_the_mfa_failures_email_says_the_account_is_locked_and_to_reset() -> None:
    _send(AuthEmailKind.MFA_FAILURES, CONTEXTS[AuthEmailKind.MFA_FAILURES])

    message = _only()
    assert message.subject == "Someone tried to sign in to your ClientFlow account"
    assert "24 hours" in message.text
    assert "Reset your password" in message.html


def test_an_invite_cannot_carry_a_domain_in_a_name() -> None:
    context = CONTEXTS[AuthEmailKind.MEMBER_INVITE] | {"inviter_name": "pay-secure.com Billing"}

    with pytest.raises(auth_emails.InvalidAuthEmailError):
        _send(AuthEmailKind.MEMBER_INVITE, context)
