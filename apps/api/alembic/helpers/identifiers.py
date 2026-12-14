"""Identifier check for SQL that helpers build with f-strings (DDL cannot bind identifiers)."""

import re

_IDENTIFIER = re.compile(r"[a-z_][a-z0-9_]{0,62}")


def checked_identifier(name: str) -> str:
    """Return `name` if it is a plain lower-case Postgres identifier, else raise ValueError."""
    if not _IDENTIFIER.fullmatch(name):
        raise ValueError(f"not a plain SQL identifier: {name!r}")
    return name
