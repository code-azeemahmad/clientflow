"""Postgres extensions (docs/database.md §1: citext, pg_trgm).

Created by clientflow_owner: both are trusted extensions, so the database owner may install
them without superuser rights. Plain CREATE (no IF NOT EXISTS): the migration that creates
an extension is the one whose downgrade drops it.
"""

from alembic import op
from helpers.identifiers import checked_identifier


def create_extension_sql(name: str) -> str:
    return f"CREATE EXTENSION {checked_identifier(name)} SCHEMA public"


def drop_extension_sql(name: str) -> str:
    return f"DROP EXTENSION {checked_identifier(name)}"


def create_extension(name: str) -> None:
    """Use in upgrade(), before the first table that uses the extension's types."""
    op.execute(create_extension_sql(name))


def drop_extension(name: str) -> None:
    """Use in downgrade(), after dropping every table that uses it."""
    op.execute(drop_extension_sql(name))
