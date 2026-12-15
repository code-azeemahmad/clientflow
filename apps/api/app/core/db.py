"""Database engine, ORM base and the only two ways to open a session.

- `tenant_session(firm_id)`: every tenant query. Postgres RLS policies only expose rows of
  the firm in `app.current_firm`.
- `system_session()`: no firm, so RLS tables show no rows. Only for work before the tenant is
  known: the `SECURITY DEFINER` functions in `docs/database.md` §4 and the global tables
  without RLS (`users`, `auth_tokens`, `sessions`, ...).

Each block owns its one transaction: it commits on success and rolls back on error. Don't
call `db.commit()` inside the block: any statement after it raises. When the transaction
begins it sets
`app.current_firm` transaction-locally: the session's firm, or '' for a system session. A
transaction-local value overrides anything left at session level on a pooled connection
(e.g. by injected SQL), and it ends with the transaction, so it never reaches the next user.

Never build `Session()` yourself. The app connects as `clientflow_app` (`DATABASE_URL`);
migrations use `MIGRATIONS_DATABASE_URL` in `alembic/env.py`.
"""

import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache
from typing import Any, ClassVar
from uuid import UUID

from sqlalchemy import Connection, DateTime, Engine, MetaData, Text, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, SessionTransaction, sessionmaker

from app.core.config import get_settings

# Constraint and index names (docs/database.md §1), so Alembic drafts are deterministic.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


_CHECK_VALUE = re.compile(r"[a-z][a-z0-9_]*")


def check_in(column: str, values: Sequence[str]) -> str:
    """`column IN ('a', 'b')` for a CHECK constraint. Values are code constants, never input."""
    if not all(_CHECK_VALUE.fullmatch(value) for value in values):
        raise ValueError("CHECK values must be lowercase snake_case codes")
    return f"{column} IN ({', '.join(f"'{value}'" for value in values)})"


CONNECT_TIMEOUT_SECONDS = 5

_SET_TENANT_SQL = text("SELECT set_config('app.current_firm', :firm_id, true)")
_FIRM_KEY = "firm_id"  # Session.info key; absent for system sessions


class Base(DeclarativeBase):
    """Declarative base for every ORM model (`app/modules/*/models.py`)."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    # Timestamps are always `timestamptz`; strings are `text` (limits are CHECKs, not varchar).
    type_annotation_map: ClassVar[dict[Any, Any]] = {datetime: DateTime(timezone=True), str: Text()}


class DatabaseNotConfiguredError(RuntimeError):
    """`DATABASE_URL` is unset (allowed outside production until a DB is needed)."""


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """The process-wide engine (one pool per process: API worker or Celery worker)."""
    database_url = get_settings().database_url
    if database_url is None:
        raise DatabaseNotConfiguredError("DATABASE_URL is not set")
    return create_engine(
        database_url.get_secret_value(),
        pool_pre_ping=True,
        hide_parameters=True,  # bound values (token hashes, emails) never appear in errors/logs
        # fail instead of hanging when Postgres is unreachable (requests, /readyz)
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS},
    )


@lru_cache(maxsize=1)
def get_sessionmaker() -> sessionmaker[Session]:
    return make_sessionmaker(get_engine())


def make_sessionmaker(bind: Engine | Connection, **options: Any) -> sessionmaker[Session]:
    """A session factory whose every transaction scopes `app.current_firm` (see module doc).

    The app uses `get_sessionmaker()`; tests bind one to a connection inside an outer
    transaction (`join_transaction_mode="create_savepoint"`) and roll it back afterwards.
    """
    factory = sessionmaker(bind=bind, expire_on_commit=False, **options)
    event.listen(factory, "after_begin", _scope_transaction_to_firm)
    return factory


def _scope_transaction_to_firm(
    session: Session, _transaction: SessionTransaction, connection: Connection
) -> None:
    firm_id = session.info.get(_FIRM_KEY)
    connection.execute(_SET_TENANT_SQL, {"firm_id": str(firm_id) if firm_id else ""})


def session_firm_id(session: Session) -> UUID | None:
    """The firm a `tenant_session` is scoped to; None for a system session."""
    firm_id = session.info.get(_FIRM_KEY)
    return firm_id if isinstance(firm_id, UUID) else None


@contextmanager
def tenant_session(firm_id: UUID) -> Iterator[Session]:
    """A transaction scoped to one firm: commits on success, rolls back on any exception."""
    if not isinstance(firm_id, UUID):
        raise TypeError("firm_id must be a uuid.UUID")
    with get_sessionmaker()(info={_FIRM_KEY: firm_id}) as db, db.begin():
        yield db


@contextmanager
def system_session() -> Iterator[Session]:
    """A transaction with no firm set: definer lookups and global (non-RLS) tables only."""
    with get_sessionmaker()() as db, db.begin():
        yield db
