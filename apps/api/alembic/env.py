"""Alembic environment: runs migrations as clientflow_owner (docs/database.md §5).

The URL comes from `MIGRATIONS_DATABASE_URL` through app settings. It is never written to
the Alembic config, never logged, and the run refuses any other role, because objects
created by e.g. a superuser would miss the default grants that clientflow_app relies on.
"""

import sys
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import Connection, create_engine, pool, text

from alembic import context

# Migrations import `helpers.rls` / `helpers.functions` from this directory (the folder name
# `alembic` is taken by the library package, so `alembic.helpers` cannot be imported).
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.core.config import get_settings
from app.core.db import Base

# Import every module that defines models here so autogenerate sees them (from T1.4 on).

MIGRATION_ROLE = "clientflow_owner"
# One migration run at a time (deploy workflow vs a manual `make migrate`).
MIGRATION_LOCK_KEY = 727_274
# A migration waits at most this long for a table lock instead of queueing every query behind it.
LOCK_TIMEOUT = "5s"

config = context.config
# Tests pass attributes={"configure_logger": False} to keep pytest's logging untouched.
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _migrations_url() -> str:
    url = get_settings().migrations_database_url
    if url is None:
        raise RuntimeError("MIGRATIONS_DATABASE_URL is not set")
    return url.get_secret_value()


def _assert_migration_role(connection: Connection) -> None:
    current, session = connection.execute(text("SELECT current_user, session_user")).one()
    # End the autobegun transaction: if one is open, Alembic treats it as the caller's and
    # never commits the migrations.
    connection.rollback()
    if current != MIGRATION_ROLE or session != MIGRATION_ROLE:
        raise RuntimeError(f"migrations must run as {MIGRATION_ROLE}, not {current}/{session}")


def run_migrations_offline() -> None:
    """Emit SQL to stdout (`alembic upgrade --sql`) without connecting or reading credentials.

    No role check is possible here: the emitted SQL must be applied as clientflow_owner.
    """
    context.configure(
        dialect_name="postgresql",
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_migrations_url(), poolclass=pool.NullPool, hide_parameters=True)
    try:
        with engine.connect() as connection:
            _assert_migration_role(connection)
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                compare_server_default=True,
            )
            with context.begin_transaction():
                connection.execute(
                    text("SELECT pg_advisory_xact_lock(:key)"), {"key": MIGRATION_LOCK_KEY}
                )
                connection.exec_driver_sql(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
