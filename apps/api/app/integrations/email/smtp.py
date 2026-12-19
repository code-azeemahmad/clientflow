"""Plain SMTP without TLS or auth, for Mailpit. Production settings refuse this backend."""

import smtplib
from email.message import EmailMessage as MimeMessage
from email.policy import default as default_policy
from email.utils import formatdate, make_msgid

from app.integrations.email.base import (
    EmailError,
    EmailMessage,
    EmailRejectedError,
)

TIMEOUT_SECONDS = 10.0
# Below SMTP's 998. The default, 78, folds a long List-Unsubscribe into something mail apps
# cannot read.
_POLICY = default_policy.clone(max_line_length=990)
_PERMANENT_REPLY = 500  # SMTP 5xx replies are final, 4xx are "try again later"


class SmtpEmailSender:
    def __init__(self, host: str, port: int) -> None:
        self._host = host
        self._port = port

    def send(self, message: EmailMessage) -> None:
        try:
            mime = _to_mime(message)
            with smtplib.SMTP(self._host, self._port, timeout=TIMEOUT_SECONDS) as client:
                client.send_message(mime)
        except OSError as exc:  # smtplib.SMTPException is an OSError
            # `from None`: the smtplib error echoes the recipient address.
            raise _classify(exc) from None
        except ValueError:  # an encoding error quotes the whole body, link included
            raise EmailRejectedError("smtp message cannot be encoded") from None


def _to_mime(message: EmailMessage) -> MimeMessage:
    mime = MimeMessage(policy=_POLICY)
    mime["From"] = message.sender
    mime["To"] = message.to
    mime["Subject"] = message.subject
    if message.reply_to is not None:
        mime["Reply-To"] = message.reply_to
    if message.unsubscribe is not None:
        mime["List-Unsubscribe"] = message.unsubscribe
    mime["Date"] = formatdate(usegmt=True)
    mime["Message-ID"] = make_msgid(domain="clientflow")
    mime.set_content(message.text)
    mime.add_alternative(message.html, subtype="html")
    return mime


def _classify(exc: OSError) -> EmailError:
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codes = [code for code, _reply in exc.recipients.values()]
    elif isinstance(exc, smtplib.SMTPResponseException):
        codes = [exc.smtp_code]
    else:
        codes = []  # connection problems
    rejected = any(code >= _PERMANENT_REPLY for code in codes)
    error = EmailRejectedError if rejected else EmailError
    detail = f" {codes[0]}" if codes else ""
    return error(f"smtp delivery failed ({type(exc).__name__}{detail})")
