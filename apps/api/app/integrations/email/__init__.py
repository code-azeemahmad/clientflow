"""Outgoing email. `get_email_sender()` returns the adapter selected by `EMAIL_BACKEND`."""

from app.core.config import get_settings
from app.integrations.email.base import EmailSender
from app.integrations.email.fake import FakeEmailSender
from app.integrations.email.resend import ResendEmailSender
from app.integrations.email.smtp import SmtpEmailSender


def get_email_sender() -> EmailSender:
    settings = get_settings()
    if settings.email_backend == "smtp" and settings.smtp_host is not None:
        return SmtpEmailSender(settings.smtp_host, settings.smtp_port)
    if settings.email_backend == "resend" and settings.resend_api_key is not None:
        return ResendEmailSender(settings.resend_api_key.get_secret_value())
    # Settings validation guarantees the variables above, so only `fake` reaches this.
    return FakeEmailSender()
