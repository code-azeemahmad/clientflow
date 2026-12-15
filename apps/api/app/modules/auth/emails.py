"""Verify-email, password-reset, invite and account-exists emails (the `emails` Celery task).

The first three carry a single-use token in their link, so none of them is written to the
email outbox, and neither the link nor the recipient appears in an exception or a log line. The
context arrives from the queue: it is validated again here before anything is sent.
"""

import re
from collections.abc import Mapping
from datetime import timedelta
from enum import StrEnum
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints, ValidationError

from app.core.config import get_settings
from app.core.request_context import strip_control_characters
from app.core.validation import is_single_address, looks_like_link
from app.integrations.email import get_email_sender
from app.integrations.email.base import EmailMessage, EmailSender
from app.integrations.email.render import render


class AuthEmailKind(StrEnum):
    VERIFY_EMAIL = "verify_email"
    RESET_PASSWORD = "reset_password"  # noqa: S105  # a kind name, not a password
    MEMBER_INVITE = "member_invite"
    ACCOUNT_EXISTS = "account_exists"  # someone signed up with a registered address
    MFA_FAILURES = "mfa_failures"  # the daily cap on wrong two-factor codes locked the account


# How long the link in each email works (docs/security.md §2). A queued message older than
# this is dropped; `account_exists` has no token, so its value only bounds the queue.
EMAIL_LIFETIMES: dict[AuthEmailKind, timedelta] = {
    AuthEmailKind.VERIFY_EMAIL: timedelta(hours=24),
    AuthEmailKind.RESET_PASSWORD: timedelta(minutes=30),
    AuthEmailKind.MEMBER_INVITE: timedelta(days=7),
    AuthEmailKind.ACCOUNT_EXISTS: timedelta(days=1),
    AuthEmailKind.MFA_FAILURES: timedelta(days=1),
}


def _describe(lifetime: timedelta) -> str:
    hours = lifetime // timedelta(hours=1)
    if hours > 24:  # noqa: PLR2004
        return f"{lifetime.days} days"
    return f"{hours} hours" if hours else f"{lifetime // timedelta(minutes=1)} minutes"


DEFAULT_FROM_DOMAIN = "clientflow.local"  # Mailpit; `resend` requires EMAIL_FROM_DOMAIN
_MAX_NAME = 120  # CHECKs on firms.name and users.full_name
_MAX_LINK = 2000
_LINK_CHARACTERS = re.compile(r"[!#-;=?-\[\]-~]+")  # printable ASCII without space " < > \


class InvalidAuthEmailError(ValueError):
    """The queued arguments are not a sendable email. Names fields, never values."""


def _one_line(value: str) -> str:
    """Names end up in the subject header: one line, no invisible characters."""
    words = (strip_control_characters(word) for word in value.split())
    line = " ".join(word for word in words if word)
    if looks_like_link(line):  # checked at the API too; a forged queue message must not pass
        raise ValueError("must not look like a link")
    return line


def _app_link(value: str) -> str:
    """Only links into the web app, so a forged queue message cannot send phishing mail."""
    base = urlsplit(str(get_settings().app_base_url))
    link = urlsplit(value)
    if not _LINK_CHARACTERS.fullmatch(value) or (link.scheme, link.netloc) != (
        base.scheme,
        base.netloc,
    ):
        raise ValueError("must be a link to APP_BASE_URL")
    return value


Name = Annotated[
    str, AfterValidator(_one_line), StringConstraints(min_length=1, max_length=_MAX_NAME)
]
Link = Annotated[str, StringConstraints(max_length=_MAX_LINK), AfterValidator(_app_link)]


class _Context(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    link: Link
    firm_name: Name | None = None  # heads the email; "ClientFlow" without one


class _MemberInvite(_Context):
    firm_name: Name
    inviter_name: Name


_CONTEXTS: dict[AuthEmailKind, type[_Context]] = {
    AuthEmailKind.VERIFY_EMAIL: _Context,
    AuthEmailKind.RESET_PASSWORD: _Context,
    AuthEmailKind.MEMBER_INVITE: _MemberInvite,
    AuthEmailKind.ACCOUNT_EXISTS: _Context,
    AuthEmailKind.MFA_FAILURES: _Context,
}
_SUBJECTS: dict[AuthEmailKind, str] = {
    AuthEmailKind.VERIFY_EMAIL: "Confirm your email for ClientFlow",
    AuthEmailKind.RESET_PASSWORD: "Reset your ClientFlow password",
    AuthEmailKind.MEMBER_INVITE: "{inviter_name} invited you to {firm_name} on ClientFlow",
    AuthEmailKind.ACCOUNT_EXISTS: "You already have a ClientFlow account",
    AuthEmailKind.MFA_FAILURES: "Someone tried to sign in to your ClientFlow account",
}


def app_url(path: str) -> str:
    """A link into the web app, for an email's `link`."""
    return f"{str(get_settings().app_base_url).rstrip('/')}{path}"


def send_auth_email(
    kind: str,
    to: str,
    context: Mapping[str, str],
    *,
    idempotency_key: str | None = None,
    sender: EmailSender | None = None,
) -> None:
    """Render and send one auth email. Raises `InvalidAuthEmailError` or `EmailError`."""
    email_kind, values = _validate(kind, to, context)
    subject = _SUBJECTS[email_kind].format(**values)
    expires_in = _describe(EMAIL_LIFETIMES[email_kind])
    rendered = render(email_kind.value, values | {"subject": subject, "expires_in": expires_in})
    domain = get_settings().email_from_domain or DEFAULT_FROM_DOMAIN
    message = EmailMessage(
        sender=f"ClientFlow <no-reply@{domain}>",
        to=to,
        subject=subject,
        text=rendered.text,
        html=rendered.html,
        idempotency_key=idempotency_key,
    )
    (sender or get_email_sender()).send(message)


def _validate(
    kind: str, to: str, context: Mapping[str, str]
) -> tuple[AuthEmailKind, dict[str, str | None]]:
    if not is_single_address(to):
        raise InvalidAuthEmailError("invalid recipient address")
    try:
        email_kind = AuthEmailKind(kind)
    except ValueError:
        raise InvalidAuthEmailError("unknown auth email kind") from None
    try:
        values = _CONTEXTS[email_kind].model_validate(dict(context))
    except ValidationError as exc:
        fields = sorted({str(error["loc"][0]) for error in exc.errors() if error["loc"]})
        raise InvalidAuthEmailError(f"invalid context: {', '.join(fields)}") from None
    return email_kind, values.model_dump()
