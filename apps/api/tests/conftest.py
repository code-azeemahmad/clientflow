import os
import secrets
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from testcontainers.community.postgres import PostgresContainer

from alembic import command
from tests.support import API_ROOT, PostgresUrls, alembic_config

# `app.main` builds the module-level ASGI app at import time, which reads settings. Force the
# test environment before any test module imports it, whatever the developer's shell exports.
os.environ["APP_ENV"] = "test"


ROLES_SQL = API_ROOT.parents[1] / "infra" / "scripts" / "create_db_roles.sql"
POSTGRES_IMAGE = "postgres:18"  # same major as compose.dev.yml and production
DB_NAME = "clientflow"
# Pristine copy taken before any test connects: CREATE DATABASE ... TEMPLATE copies the
# schema privileges and default privileges set by the role script (they live per database).
TEMPLATE_DB_NAME = "clientflow_template"


def _reset_db_caches() -> None:
    from app.core.db import get_engine, get_sessionmaker  # noqa: PLC0415

    if get_engine.cache_info().currsize:
        get_engine().dispose()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()


@pytest.fixture(autouse=True)
def isolated_settings_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run every test with only `APP_ENV=test` set among the settings variables."""
    from app.core.config import Settings, get_settings  # noqa: PLC0415

    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()
    _reset_db_caches()
    yield
    get_settings.cache_clear()
    _reset_db_caches()


@pytest.fixture
def client() -> Iterator[TestClient]:
    """An HTTP client against a fresh app instance (no shared state between tests)."""
    from app.main import create_app  # noqa: PLC0415

    with TestClient(create_app()) as test_client:
        yield test_client


# --- PostgreSQL (testcontainers) ------------------------------------------------------------


@pytest.fixture(scope="session")
def postgres() -> Iterator[PostgresUrls]:
    """A Postgres 18 cluster initialised with the real role script (one per test session).

    The image's entrypoint runs `create_db_roles.sql` before the server accepts TCP
    connections, and the container waits on a TCP query, so the roles exist on yield.
    """
    passwords = {role: secrets.token_hex(16) for role in ("superuser", "owner", "app")}
    container = (
        PostgresContainer(
            POSTGRES_IMAGE,
            username="postgres",
            password=passwords["superuser"],
            dbname=DB_NAME,
            driver="psycopg",
        )
        .with_env("CLIENTFLOW_OWNER_PASSWORD", passwords["owner"])
        .with_env("CLIENTFLOW_APP_PASSWORD", passwords["app"])
        .with_volume_mapping(
            str(ROLES_SQL), "/docker-entrypoint-initdb.d/10_create_db_roles.sql", "ro"
        )
    )
    with container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(5432)

        def url(user: str, password: str) -> str:
            return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{DB_NAME}"

        urls = PostgresUrls(
            superuser=url("postgres", passwords["superuser"]),
            owner=url("clientflow_owner", passwords["owner"]),
            app=url("clientflow_app", passwords["app"]),
        )
        _run_as_superuser(urls, f"CREATE DATABASE {TEMPLATE_DB_NAME} TEMPLATE {DB_NAME}")
        yield urls


@contextmanager
def _scratch(postgres: PostgresUrls) -> Iterator[PostgresUrls]:
    name = f"scratch_{secrets.token_hex(6)}"
    _run_as_superuser(
        postgres,
        f"CREATE DATABASE {name} TEMPLATE {TEMPLATE_DB_NAME} OWNER clientflow_owner",
        f"REVOKE ALL ON DATABASE {name} FROM PUBLIC",
        f"GRANT CONNECT ON DATABASE {name} TO clientflow_app",
    )
    try:
        yield postgres.for_database(name)
    finally:
        _run_as_superuser(postgres, f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture
def scratch_database(postgres: PostgresUrls) -> Iterator[PostgresUrls]:
    """A fresh database with the role script's privileges, dropped after the test."""
    with _scratch(postgres) as urls:
        yield urls


@pytest.fixture(scope="module")
def migrated_database(postgres: PostgresUrls) -> Iterator[PostgresUrls]:
    """A scratch database at `alembic upgrade head`, shared by one test module.

    Tests sharing it must use fresh ids (uuid4) instead of relying on empty tables.
    """
    with _scratch(postgres) as urls, pytest.MonkeyPatch.context() as patch:
        patch.setenv("MIGRATIONS_DATABASE_URL", urls.owner)
        command.upgrade(alembic_config(), "head")
        yield urls


@pytest.fixture
def migrated_app(migrated_database: PostgresUrls, monkeypatch: pytest.MonkeyPatch) -> PostgresUrls:
    """Point the application's settings at `migrated_database` as clientflow_app."""
    return _point_app_at(migrated_database, monkeypatch)


def _run_as_superuser(postgres: PostgresUrls, *statements: str) -> None:
    """Cluster-level DDL (CREATE/DROP DATABASE) needs autocommit and another database."""
    engine = create_engine(
        postgres.for_database("postgres").superuser, isolation_level="AUTOCOMMIT"
    )
    try:
        with engine.connect() as connection:
            for statement in statements:
                connection.exec_driver_sql(statement)
    finally:
        engine.dispose()


@pytest.fixture
def owner_engine(postgres: PostgresUrls) -> Iterator[Engine]:
    engine = create_engine(postgres.owner)
    yield engine
    engine.dispose()


def _point_app_at(urls: PostgresUrls, monkeypatch: pytest.MonkeyPatch) -> PostgresUrls:
    """Point the application's settings at `urls` as clientflow_app and reset the engine."""
    from app.core.config import get_settings  # noqa: PLC0415

    monkeypatch.setenv("DATABASE_URL", urls.app)
    get_settings.cache_clear()
    _reset_db_caches()
    return urls


@pytest.fixture
def app_database(postgres: PostgresUrls, monkeypatch: pytest.MonkeyPatch) -> PostgresUrls:
    """Point the application's settings at the (unmigrated) test database as clientflow_app."""
    return _point_app_at(postgres, monkeypatch)


@pytest.fixture
def tenant_table(owner_engine: Engine) -> Iterator[str]:
    """A throwaway tenant table (created as clientflow_owner, RLS enabled + forced)."""
    from helpers.rls import enable_rls_sql  # noqa: PLC0415  # alembic/helpers on pythonpath

    table = f"probe_{secrets.token_hex(6)}"
    with owner_engine.begin() as connection:
        connection.exec_driver_sql(
            f"CREATE TABLE {table} (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),"
            " firm_id uuid NOT NULL, note text NOT NULL)"
        )
        for statement in enable_rls_sql(table):
            connection.exec_driver_sql(statement)
    yield table
    with owner_engine.begin() as connection:
        connection.exec_driver_sql(f"DROP TABLE {table}")
