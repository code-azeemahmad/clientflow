"""The email adapter contract.

Messages can carry single-use tokens, so bodies and recipients are left out of `repr`, and
adapter errors never include the message, the address or the provider's error text.
"""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class EmailMessage:
    sender: str  # `Name <address>`
    to: str = field(repr=False)
    subject: str
    text: str = field(repr=False)
    html: str = field(repr=False)
    idempotency_key: str | None = None  # same key on every retry of one send
    reply_to: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        # Names and titles that users typed end up here: see `header_text`.
        object.__setattr__(self, "sender", header_text(self.sender))
        object.__setattr__(self, "subject", header_text(self.subject))


def header_text(value: str) -> str:
    """Break MIME encoded words (`=?utf-8?b?...?=`): mail software decodes them, which would
    put a link the name checks refused into the subject or From line."""
    return value.replace("=?", "= ?")


def format_sender(name: str, address: str) -> str:
    """`"Name" <address>`, quoted so a comma or bracket in a name cannot add an address."""
    quoted = name.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{quoted}" <{address}>'


class EmailError(Exception):
    """Delivery failed for now (network, rate limit, provider outage): worth retrying."""


class EmailRejectedError(EmailError):
    """The provider refused the message or our credentials: retrying cannot help."""


class EmailSender(Protocol):
    def send(self, message: EmailMessage) -> None:
        """Hand the message to the provider, or raise `EmailError`."""
        ...


class EmailQuotaError(EmailRejectedError):
    """Today's sending quota is used up: pointless to retry now, worth it later."""
