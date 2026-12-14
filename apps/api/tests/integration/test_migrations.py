"""Alembic end to end as clientflow_owner on a fresh database (docs/database.md §5)."""

from collections.abc import Iterator

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, text

from alembic import command
from tests.conftest import API_ROOT
from tests.support import PostgresUrls

TABLE_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


def _alembic_config() -> Config:
    # Keep pytest's logging intact: env.py skips fileConfig for this attribute.
    return Config(str(API_ROOT / "alembic.ini"), attributes={"configure_logger": False})


@pytest.fixture
def migrations_db(
    scratch_database: PostgresUrls, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Engine]:
    """MIGRATIONS_DATABASE_URL points at a scratch database; yields an owner engine on it."""
    monkeypatch.setenv("MIGRATIONS_DATABASE_URL", scratch_database.owner)
    engine = create_engine(scratch_database.owner)
    yield engine
    engine.dispose()


def _current_revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar()


def test_upgrade_downgrade_upgrade(migrations_db: Engine) -> None:
    config = _alembic_config()
    head = ScriptDirectory.from_config(config).get_current_head()

    command.upgrade(config, "head")
    assert _current_revision(migrations_db) == head

    command.downgrade(config, "-1")
    assert _current_revision(migrations_db) != head

    command.upgrade(config, "head")
    assert _current_revision(migrations_db) == head


def test_app_role_has_no_privilege_on_alembic_version(migrations_db: Engine) -> None:
    command.upgrade(_alembic_config(), "head")

    with migrations_db.connect() as connection:
        granted = [
            privilege
            for privilege in TABLE_PRIVILEGES
            if connection.execute(
                text("SELECT has_table_privilege('clientflow_app', 'alembic_version', :p)"),
                {"p": privilege},
            ).scalar_one()
        ]

    assert granted == []


def test_migrations_refuse_any_role_but_the_owner(
    scratch_database: PostgresUrls, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MIGRATIONS_DATABASE_URL", scratch_database.superuser)

    with pytest.raises(RuntimeError, match="clientflow_owner"):
        command.upgrade(_alembic_config(), "head")


def test_migrations_require_the_migrations_url() -> None:
    with pytest.raises(RuntimeError, match="MIGRATIONS_DATABASE_URL"):
        command.upgrade(_alembic_config(), "head")


def test_offline_mode_emits_sql_without_credentials(capsys: pytest.CaptureFixture[str]) -> None:
    command.upgrade(_alembic_config(), "head", sql=True)

    output = capsys.readouterr().out
    assert "REVOKE ALL ON alembic_version FROM clientflow_app" in output
