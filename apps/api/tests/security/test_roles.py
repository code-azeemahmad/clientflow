"""The privilege boundary created by infra/scripts/create_db_roles.sql (D-27)."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.support import PostgresUrls

DEFINER = "clientflow_definer"


@pytest.fixture
def app_connection(postgres: PostgresUrls) -> Iterator[Connection]:
    engine = create_engine(postgres.app)
    with engine.connect() as connection:
        yield connection
    engine.dispose()


def _scalar(connection: Connection, sql: str) -> object:
    return connection.execute(text(sql)).scalar_one()


def test_only_the_definer_bypasses_rls(owner_engine: Engine) -> None:
    with owner_engine.connect() as connection:
        roles = connection.execute(
            text(
                "SELECT rolname, rolbypassrls, rolcanlogin FROM pg_roles"
                " WHERE rolname LIKE 'clientflow%' ORDER BY rolname"
            )
        ).all()

    assert [tuple(row) for row in roles] == [
        ("clientflow_app", False, True),
        ("clientflow_definer", True, False),
        ("clientflow_owner", False, True),
    ]


def test_owner_may_set_but_not_inherit_the_definer_role(owner_engine: Engine) -> None:
    with owner_engine.connect() as connection:
        members = connection.execute(
            text(
                "SELECT pg_get_userbyid(member), inherit_option, set_option, admin_option"
                " FROM pg_auth_members WHERE roleid = 'clientflow_definer'::regrole"
            )
        ).all()

    assert [tuple(row) for row in members] == [("clientflow_owner", False, True, False)]


def test_definer_has_no_standing_create_on_public(owner_engine: Engine) -> None:
    with owner_engine.connect() as connection:
        assert (
            _scalar(connection, f"SELECT has_schema_privilege('{DEFINER}', 'public', 'CREATE')")
            is False
        )
        assert (
            _scalar(connection, f"SELECT has_schema_privilege('{DEFINER}', 'public', 'USAGE')")
            is True
        )


def test_app_cannot_assume_the_definer_role(app_connection: Connection) -> None:
    assert _scalar(app_connection, f"SELECT pg_has_role('{DEFINER}', 'MEMBER')") is False
    with pytest.raises(DBAPIError, match="permission denied"):
        app_connection.execute(text(f"SET ROLE {DEFINER}"))


def test_app_cannot_create_objects(app_connection: Connection) -> None:
    assert _scalar(app_connection, "SELECT has_schema_privilege('public', 'CREATE')") is False
    with pytest.raises(DBAPIError, match="permission denied"):
        app_connection.execute(text("CREATE TEMP TABLE shadow (id int)"))


def test_app_role_has_query_timeouts(owner_engine: Engine) -> None:
    with owner_engine.connect() as connection:
        settings = connection.execute(
            text(
                "SELECT unnest(setconfig) FROM pg_db_role_setting"
                " WHERE setrole = 'clientflow_app'::regrole AND setdatabase = 0"
            )
        ).scalars()

        assert sorted(settings) == [
            "idle_in_transaction_session_timeout=30s",
            "statement_timeout=15s",
        ]
