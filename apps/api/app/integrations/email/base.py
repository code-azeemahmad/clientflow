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


class EmailError(Exception):
    """Delivery failed for now (network, rate limit, provider outage): worth retrying."""


class EmailRejectedError(EmailError):
    """The provider refused the message or our credentials: retrying cannot help."""


class EmailSender(Protocol):
    def send(self, message: EmailMessage) -> None:
        """Hand the message to the provider, or raise `EmailError`."""
        ...
