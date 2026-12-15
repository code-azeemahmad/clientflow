"""Cursor pagination (docs/api.md §1): `?limit=50&cursor=…` → `{items, next_cursor}`.

A cursor is the sort key of the last row returned, as URL-safe base64 JSON. It is opaque to
clients but not secret: it only repeats values the caller already saw, and every query that
uses it still runs under RLS and the service's firm filter.
"""

import base64
import binascii
import json

from app.core.errors import FieldError, ValidationFailedError
from app.core.request_context import strip_control_characters

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100
# The longest key: a 200-character name of 4-byte UTF-8 characters + a UUID → 1,124 characters.
MAX_CURSOR_LENGTH = 1200


def encode_cursor(key: list[str]) -> str:
    raw = json.dumps(key, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str, size: int) -> list[str]:
    """The sort key a cursor carries, or `422 validation_failed` on field `cursor`."""
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        key = json.loads(raw)
    except binascii.Error, ValueError:
        key = None
    if not (isinstance(key, list) and len(key) == size and all(map(_is_clean_text, key))):
        raise ValidationFailedError(
            [FieldError(field="cursor", code="invalid_cursor", message="Invalid cursor.")]
        )
    return key


def _is_clean_text(value: object) -> bool:
    """A string Postgres can take as a parameter: no NUL or other control character, no lone
    surrogate (JSON can carry both)."""
    if not isinstance(value, str) or strip_control_characters(value) != value:
        return False
    try:
        value.encode()
    except UnicodeEncodeError:
        return False
    return True
