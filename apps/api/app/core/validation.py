"""Input checks shared by request schemas and queued-job arguments."""

import re

from app.core.request_context import strip_control_characters

MAX_EMAIL_LENGTH = 254
# No comments, groups or quoting: mail libraries re-read those as a different recipient.
_ADDRESS = re.compile(r"[^@\s<>,;:\"\\()\[\]]+@[^@\s<>,;:\"\\()\[\]]+")


def is_single_address(value: str) -> bool:
    """True for one plain `local@domain` address: nothing a mail library could reinterpret."""
    return (
        len(value) <= MAX_EMAIL_LENGTH
        and _ADDRESS.fullmatch(value) is not None
        and "=?" not in value  # an encoded word
        and value == strip_control_characters(value)
    )
