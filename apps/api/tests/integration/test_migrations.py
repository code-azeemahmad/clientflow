"""Alembic end to end as clientflow_owner on a fresh database (docs/database.md §5)."""

import os
import subprocess
import sys
from collections.abc import Iterator

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, text

from alembic import command
from tests.support import API_ROOT, PostgresUrls, alembic_config

TABLE_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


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
    config = alembic_config()
    head = ScriptDirectory.from_config(config).get_current_head()

    command.upgrade(config, "head")
    assert _current_revision(migrations_db) == head

    command.downgrade(config, "-1")
    assert _current_revision(migrations_db) != head

    command.upgrade(config, "head")
    assert _current_revision(migrations_db) == head


def test_app_role_has_no_privilege_on_alembic_version(migrations_db: Engine) -> None:
    command.upgrade(alembic_config(), "head")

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
        command.upgrade(alembic_config(), "head")


def test_migrations_require_the_migrations_url() -> None:
    with pytest.raises(RuntimeError, match="MIGRATIONS_DATABASE_URL"):
        command.upgrade(alembic_config(), "head")


def test_offline_mode_emits_sql_without_credentials(capsys: pytest.CaptureFixture[str]) -> None:
    command.upgrade(alembic_config(), "head", sql=True)

    output = capsys.readouterr().out
    assert "REVOKE ALL ON alembic_version FROM clientflow_app" in output


def test_alembic_cli_loads_migrations_that_import_helpers() -> None:
    """`alembic revision`/`history` import every migration before env.py runs (alembic.ini)."""
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    result = subprocess.run(  # fixed argv, no shell
        [sys.executable, "-m", "alembic", "history"],
        cwd=API_ROOT,
        env=env | {"APP_ENV": "test"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "revoke firm delete" in result.stdout
