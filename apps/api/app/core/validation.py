"""Input checks shared by request schemas and queued-job arguments."""

import re
import unicodedata

from pydantic import BaseModel, StringConstraints
from pydantic_core import PydanticCustomError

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
    # NFKC folds full-width letters and dots (U+FF0E, U+FF61); IDNA also reads U+3002 as a dot.
    folded = unicodedata.normalize("NFKC", value).replace("\u3002", ".")
    lowered = folded.lower()
    return "://" in lowered or "www." in lowered or _DOMAIN_LIKE.search(folded) is not None


def one_line(value: str) -> str:
    """Collapse whitespace to single spaces; `ValueError` on control or invisible characters."""
    line = " ".join(value.split())
    if strip_control_characters(line) != line:
        raise ValueError("control characters are not allowed")
    return line


def clean_name(value: str) -> str:
    """One visible line, no links: names appear in email that carries our domain.

    Raises `ValueError` for anything a mail client could turn into a link (`looks_like_link`).
    """
    line = one_line(value)
    if looks_like_link(line):
        raise ValueError("not a name")
    return line


def multi_line(value: str) -> str:
    """Several lines allowed; other control and invisible characters are dropped."""
    lines = (strip_control_characters(line).rstrip() for line in value.splitlines())
    return "\n".join(lines).strip()


def raw_cap(limit: int) -> StringConstraints:
    """A length check on the input as sent, placed before a cleaning validator.

    Cleaning runs over the whole string before the real `max_length` sees the result, so
    without this a 10 MB field costs about a second of CPU. Four times the limit leaves room
    for whitespace and invisible characters that cleaning removes.
    """
    return StringConstraints(max_length=4 * limit)


def clean_title(value: str) -> str:
    """Like `clean_name`, for checklist and request titles (they go into reminder emails)."""
    line = one_line(value)
    if looks_like_link(line):
        raise ValueError("no web addresses or file names (write `P60`, not `P60.pdf`)")
    return line


def clean_note(value: str) -> str:
    """A note shown to a client (portal, emails): several lines, at most one blank line in a
    row, and nothing a mail client would turn into a link."""
    lines: list[str] = []
    for line in multi_line(value).splitlines():
        if line or (lines and lines[-1]):
            lines.append(line)
    if any(looks_like_link(line) for line in lines):
        raise ValueError("no web addresses (the client may get this note by email)")
    return "\n".join(lines).strip()


def refuse_nulls(model: BaseModel, names: set[str]) -> None:
    """In a PATCH body, None means "not sent": an explicit `null` is an error."""
    for name in sorted(names):
        if getattr(model, name) is None:
            raise PydanticCustomError("not_nullable", "{field} cannot be null", {"field": name})
