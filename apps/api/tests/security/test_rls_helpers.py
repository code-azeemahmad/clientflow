"""RLS policy and SECURITY DEFINER helpers, exercised through the real roles.

The table is owned by clientflow_owner; queries run as clientflow_app through
`tenant_session` / `system_session`, exactly as the application will.
"""

import secrets
from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from helpers.functions import (
    DefinerFunction,
    create_definer_function,
    create_definer_function_sql,
    drop_definer_function,
    drop_definer_function_sql,
    grant_definer_select,
    grant_definer_select_sql,
    revoke_definer_select,
    revoke_definer_select_sql,
)
from helpers.rls import disable_rls, disable_rls_sql, enable_rls
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.db import system_session, tenant_session
from tests.support import PostgresUrls, insert_note, notes

FIRM_A = UUID("00000000-0000-4000-8000-00000000000a")
FIRM_B = UUID("00000000-0000-4000-8000-00000000000b")


@pytest.fixture
def seeded_table(app_database: PostgresUrls, tenant_table: str) -> str:
    for firm_id, note in ((FIRM_A, "a"), (FIRM_B, "b")):
        with tenant_session(firm_id) as db:
            insert_note(db, tenant_table, firm_id, note)
    return tenant_table


def test_tenant_sees_only_its_own_rows(seeded_table: str) -> None:
    with tenant_session(FIRM_A) as db:
        assert notes(db, seeded_table) == ["a"]


def test_unset_firm_sees_no_rows_and_does_not_error(seeded_table: str) -> None:
    # The pooled connection has used app.current_firm before, so the setting reads as ''.
    with tenant_session(FIRM_A):
        pass
    with system_session() as db:
        assert notes(db, seeded_table) == []


def test_unknown_firm_sees_no_rows(seeded_table: str) -> None:
    with tenant_session(uuid4()) as db:
        assert notes(db, seeded_table) == []


def test_insert_for_another_firm_is_rejected(seeded_table: str) -> None:
    with pytest.raises(DBAPIError, match="row-level security"), tenant_session(FIRM_A) as db:
        insert_note(db, seeded_table, FIRM_B, "smuggled")


def test_update_and_delete_cannot_touch_another_firm(seeded_table: str) -> None:
    with tenant_session(FIRM_A) as db:
        updated = db.execute(text(f"UPDATE {seeded_table} SET note = 'x' WHERE note = 'b'"))  # noqa: S608
        deleted = db.execute(text(f"DELETE FROM {seeded_table} WHERE note = 'b'"))  # noqa: S608
        assert updated.rowcount == 0  # type: ignore[attr-defined]
        assert deleted.rowcount == 0  # type: ignore[attr-defined]

    with tenant_session(FIRM_B) as db:
        assert notes(db, seeded_table) == ["b"]


def test_moving_a_row_to_another_firm_is_rejected(seeded_table: str) -> None:
    with pytest.raises(DBAPIError, match="row-level security"), tenant_session(FIRM_A) as db:
        db.execute(
            text(f"UPDATE {seeded_table} SET firm_id = :other"),  # noqa: S608
            {"other": FIRM_B},
        )


def test_rls_is_enabled_and_forced(owner_engine: Engine, tenant_table: str) -> None:
    with owner_engine.connect() as connection:
        enabled, forced = connection.execute(
            text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class"
                " WHERE oid = CAST(:t AS regclass)"
            ),
            {"t": tenant_table},
        ).one()

    assert enabled is True
    assert forced is True


def test_forced_rls_applies_to_the_table_owner(owner_engine: Engine, seeded_table: str) -> None:
    with owner_engine.connect() as connection:
        count = connection.execute(text(f"SELECT count(*) FROM {seeded_table}")).scalar_one()  # noqa: S608

    assert count == 0


def test_disable_rls_reverses_enable(owner_engine: Engine, seeded_table: str) -> None:
    with owner_engine.begin() as connection:
        for statement in disable_rls_sql(seeded_table):
            connection.exec_driver_sql(statement)
        count = connection.execute(text(f"SELECT count(*) FROM {seeded_table}")).scalar_one()  # noqa: S608

    assert count == 2


# --- SECURITY DEFINER functions -------------------------------------------------------------


@pytest.fixture
def firms_with_rows(owner_engine: Engine, seeded_table: str) -> Iterator[DefinerFunction]:
    function = DefinerFunction(
        name=f"firms_in_{seeded_table}",
        arguments="",
        returns="TABLE (firm_id uuid)",
        body=f"SELECT DISTINCT firm_id FROM {seeded_table} ORDER BY firm_id",  # noqa: S608
    )
    with owner_engine.begin() as connection:
        for statement in grant_definer_select_sql(seeded_table) + create_definer_function_sql(
            function
        ):
            connection.exec_driver_sql(statement)
    yield function
    with owner_engine.begin() as connection:
        for statement in drop_definer_function_sql(function) + revoke_definer_select_sql(
            seeded_table
        ):
            connection.exec_driver_sql(statement)


def test_definer_function_reads_across_firms_for_the_app(
    firms_with_rows: DefinerFunction,
) -> None:
    with system_session() as db:
        firm_ids = db.execute(text(f"SELECT firm_id FROM {firms_with_rows.name}()")).scalars()  # noqa: S608

        assert list(firm_ids) == [FIRM_A, FIRM_B]


def test_definer_function_is_owned_by_definer_with_pinned_search_path(
    owner_engine: Engine, firms_with_rows: DefinerFunction
) -> None:
    with owner_engine.connect() as connection:
        owner, is_definer, config, public_can_execute, app_can_execute = connection.execute(
            text(
                "SELECT pg_get_userbyid(p.proowner), p.prosecdef, p.proconfig,"
                " coalesce((SELECT bool_or(a.grantee = 0) FROM aclexplode(p.proacl) a), true),"
                " has_function_privilege('clientflow_app', p.oid, 'EXECUTE')"
                " FROM pg_proc p WHERE p.proname = :name"
            ),
            {"name": firms_with_rows.name},
        ).one()

    assert owner == "clientflow_definer"
    assert is_definer is True
    assert config == ["search_path=pg_catalog, public, pg_temp"]
    assert public_can_execute is False
    assert app_can_execute is True


def test_app_cannot_read_the_table_directly_without_a_firm(
    firms_with_rows: DefinerFunction, seeded_table: str
) -> None:
    with system_session() as db:
        assert notes(db, seeded_table) == []


def test_definer_role_cannot_log_in(owner_engine: Engine) -> None:
    with owner_engine.connect() as connection:
        can_login, bypasses_rls = connection.execute(
            text(
                "SELECT rolcanlogin, rolbypassrls FROM pg_roles"
                " WHERE rolname = 'clientflow_definer'"
            )
        ).one()

    assert can_login is False
    assert bypasses_rls is True


def test_definer_helpers_return_the_migration_to_the_owner_role(
    owner_engine: Engine, tenant_table: str
) -> None:
    function = DefinerFunction(
        name=f"count_{tenant_table}",
        arguments="",
        returns="bigint",
        body=f"SELECT count(*) FROM {tenant_table}",  # noqa: S608
    )
    with owner_engine.begin() as connection:
        for statement in grant_definer_select_sql(tenant_table) + create_definer_function_sql(
            function
        ):
            connection.exec_driver_sql(statement)
        role_after_create = connection.execute(text("SELECT current_user")).scalar_one()
        for statement in drop_definer_function_sql(function) + revoke_definer_select_sql(
            tenant_table
        ):
            connection.exec_driver_sql(statement)
        role_after_drop = connection.execute(text("SELECT current_user")).scalar_one()

    assert role_after_create == "clientflow_owner"
    assert role_after_drop == "clientflow_owner"
    with owner_engine.connect() as connection:
        definer_can_create = connection.execute(
            text("SELECT has_schema_privilege('clientflow_definer', 'public', 'CREATE')")
        ).scalar_one()
    assert definer_can_create is False


def test_migration_wrappers_apply_and_revert_through_alembic_op(owner_engine: Engine) -> None:
    table = f"wrapped_{secrets.token_hex(6)}"
    function = DefinerFunction(
        name=f"count_{table}",
        arguments="",
        returns="bigint",
        body=f"SELECT count(*) FROM {table}",  # noqa: S608
    )

    with (
        owner_engine.begin() as connection,
        Operations.context(MigrationContext.configure(connection)),
    ):
        connection.exec_driver_sql(f"CREATE TABLE {table} (firm_id uuid NOT NULL)")
        enable_rls(table)
        grant_definer_select(table)
        create_definer_function(function)

    with owner_engine.connect() as connection:
        assert _rls_flags(connection, table) == (True, True)
        assert _function_owner(connection, function.name) == "clientflow_definer"

    with (
        owner_engine.begin() as connection,
        Operations.context(MigrationContext.configure(connection)),
    ):
        drop_definer_function(function)
        revoke_definer_select(table)
        disable_rls(table)
        assert connection.execute(text("SELECT current_user")).scalar_one() == "clientflow_owner"

    with owner_engine.begin() as connection:
        assert _rls_flags(connection, table) == (False, False)
        assert _function_owner(connection, function.name) is None
        connection.exec_driver_sql(f"DROP TABLE {table}")


def _rls_flags(connection: Connection, table: str) -> tuple[bool, bool]:
    row = connection.execute(
        text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = :t"),
        {"t": table},
    ).one()
    return (row.relrowsecurity, row.relforcerowsecurity)


def _function_owner(connection: Connection, name: str) -> str | None:
    return connection.execute(
        text("SELECT pg_get_userbyid(proowner) FROM pg_proc WHERE proname = :name"),
        {"name": name},
    ).scalar()
