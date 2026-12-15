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


# A dot followed by two letters inside a word: mail clients turn `pay-secure.com` into a link.
_DOMAIN_LIKE = re.compile(r"[a-z0-9-]\.[a-z]{2,}", re.IGNORECASE)


def looks_like_link(value: str) -> bool:
    """True for text a mail client could show as a link: a URL, `www.` or a bare domain.

    Names go into email sent from our domain, so they must not carry a phishing link. The
    price: a name written like `J.Smith` is refused too (`J. Smith` is fine).
    """
    lowered = value.lower()
    return "://" in lowered or "www." in lowered or _DOMAIN_LIKE.search(value) is not None
