"""Schema-wide tenancy guard (docs/database.md §4-5): runs against `alembic upgrade head`, so
every future migration is checked without editing this file.

- every table with `firm_id` (minus the pre-tenant allow-list) and `firms` itself has RLS
  enabled **and** forced, with exactly the `tenant_isolation` policy the helper writes;
- only `clientflow_definer` bypasses RLS (besides superusers), and it cannot create objects;
- every SECURITY DEFINER function is owned by the definer, pins `search_path` and is not
  executable by PUBLIC;
- nothing sidesteps the scan: no user schema besides `public`, no view without
  `security_invoker` (an owner's view would bypass RLS).

Tenant tables are recognised by the `firm_id` column (database.md §1 convention).
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine, text

from tests.support import PostgresUrls

# Read before the tenant is known (resolve_session / token lookups): no RLS by design.
RLS_ALLOW_LIST = frozenset({"sessions", "auth_tokens"})
TENANT_ROOT = "firms"  # isolated on `id`
POLICY_NAME = "tenant_isolation"
DEFINER_ROLE = "clientflow_definer"
SEARCH_PATH_SETTING = "search_path=pg_catalog, public, pg_temp"


def _policy_expression(column: str) -> str:
    """`enable_rls()`'s condition as Postgres renders it in pg_policies."""
    return f"({column} = (NULLIF(current_setting('app.current_firm'::text, true), ''::text))::uuid)"


@pytest.fixture(scope="module")
def schema(migrated_database: PostgresUrls) -> Iterator[Connection]:
    engine = create_engine(migrated_database.owner, isolation_level="AUTOCOMMIT")  # read-only
    with engine.connect() as connection:
        yield connection
    engine.dispose()


def _tenant_tables(schema: Connection) -> dict[str, str]:
    """Table → the column its policy must check."""
    with_firm_id = schema.execute(
        text(
            "SELECT c.table_name FROM information_schema.columns AS c"
            " JOIN information_schema.tables AS t USING (table_schema, table_name)"
            " WHERE c.table_schema = 'public' AND c.column_name = 'firm_id'"
            " AND t.table_type = 'BASE TABLE'"
        )
    ).scalars()
    tables = {table: "firm_id" for table in with_firm_id if table not in RLS_ALLOW_LIST}
    return tables | {TENANT_ROOT: "id"}


def test_allow_list_only_names_existing_firm_id_tables(schema: Connection) -> None:
    """A stale allow-list entry would silently exempt a future table of the same name."""
    with_firm_id = set(
        schema.execute(
            text(
                "SELECT table_name FROM information_schema.columns"
                " WHERE table_schema = 'public' AND column_name = 'firm_id'"
            )
        ).scalars()
    )

    assert with_firm_id >= RLS_ALLOW_LIST


def _unprotected_tables(schema: Connection) -> set[str]:
    tables = _tenant_tables(schema)
    rows = schema.execute(
        text(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class"
            " WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p')"
            " AND relname = ANY(:tables)"
        ),
        {"tables": list(tables)},
    ).all()
    protected = {row.relname for row in rows if row.relrowsecurity and row.relforcerowsecurity}
    return set(tables) - protected


def test_every_tenant_table_has_rls_enabled_and_forced(schema: Connection) -> None:
    assert _unprotected_tables(schema) == set()


def test_the_guard_catches_a_table_without_rls(migrated_database: PostgresUrls) -> None:
    """A future migration that forgets enable_rls() must fail the suite (DDL rolled back)."""
    engine = create_engine(migrated_database.owner)
    try:
        with engine.connect() as connection:
            connection.execute(text("CREATE TABLE probe_forgotten (id uuid, firm_id uuid)"))
            connection.execute(text("CREATE TABLE probe_not_forced (id uuid, firm_id uuid)"))
            connection.execute(text("ALTER TABLE probe_not_forced ENABLE ROW LEVEL SECURITY"))
            unprotected = _unprotected_tables(connection)
            connection.rollback()
    finally:
        engine.dispose()

    assert unprotected == {"probe_forgotten", "probe_not_forced"}


def test_every_tenant_table_has_exactly_the_isolation_policy(schema: Connection) -> None:
    tables = _tenant_tables(schema)
    rows = schema.execute(
        text(
            "SELECT tablename, policyname, permissive, roles, cmd, qual, with_check"
            " FROM pg_policies WHERE schemaname = 'public'"
        )
    ).all()

    policies = {row.tablename: row for row in rows}
    assert len(rows) == len(policies), "a table has more than one policy"
    assert set(policies) == set(tables), "policies on tables outside the tenant set"
    for table, column in tables.items():
        policy = policies[table]
        expected = _policy_expression(column)
        assert (policy.policyname, policy.permissive, policy.cmd) == (
            POLICY_NAME,
            "PERMISSIVE",
            "ALL",
        ), table
        assert policy.roles == ["public"], table
        assert (policy.qual, policy.with_check) == (expected, expected), table


def test_only_the_definer_bypasses_rls(schema: Connection) -> None:
    bypassing = set(
        schema.execute(
            text("SELECT rolname FROM pg_roles WHERE rolbypassrls AND NOT rolsuper")
        ).scalars()
    )

    assert bypassing == {DEFINER_ROLE}


def test_the_definer_cannot_log_in_or_create_objects(schema: Connection) -> None:
    row = schema.execute(
        text(
            "SELECT rolcanlogin,"
            " has_schema_privilege(:role, 'public', 'CREATE')"
            " OR has_database_privilege(:role, current_database(), 'CREATE') AS can_create,"
            " (SELECT count(*) FROM pg_class WHERE relowner = r.oid) AS owned_relations"
            " FROM pg_roles AS r WHERE rolname = :role"
        ),
        {"role": DEFINER_ROLE},
    ).one()

    assert (row.rolcanlogin, row.can_create, row.owned_relations) == (False, False, 0)


def test_every_security_definer_function_is_locked_down(schema: Connection) -> None:
    rows = schema.execute(
        text(
            "SELECT p.proname, pg_get_userbyid(p.proowner) AS owner, p.proconfig,"
            " has_function_privilege('public', p.oid, 'EXECUTE') AS public_execute"
            " FROM pg_proc AS p"
            " WHERE p.pronamespace = 'public'::regnamespace AND p.prosecdef"
        )
    ).all()

    assert rows, "expected the pre-tenant functions of database.md §4"
    for row in rows:
        assert row.owner == DEFINER_ROLE, row.proname
        assert row.proconfig == [SEARCH_PATH_SETTING], row.proname
        assert not row.public_execute, row.proname


def test_the_app_role_cannot_create_objects(schema: Connection) -> None:
    can_create = schema.execute(
        text(
            "SELECT has_schema_privilege('clientflow_app', 'public', 'CREATE'),"
            " has_database_privilege('clientflow_app', current_database(), 'TEMPORARY')"
        )
    ).one()

    assert tuple(can_create) == (False, False)


def test_public_is_the_only_user_schema(schema: Connection) -> None:
    """The guard scans `public`; a tenant table elsewhere would escape it."""
    schemas = set(
        schema.execute(
            text(
                "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%'"
                " AND nspname <> 'information_schema'"
            )
        ).scalars()
    )

    assert schemas == {"public"}


def test_views_run_with_the_callers_rls(schema: Connection) -> None:
    """A view executes as its owner unless security_invoker is set, bypassing RLS."""
    unsafe = set(
        schema.execute(
            text(
                "SELECT relname FROM pg_class"
                " WHERE relnamespace = 'public'::regnamespace AND relkind IN ('v', 'm')"
                " AND NOT coalesce('security_invoker=true' = ANY(reloptions), false)"
            )
        ).scalars()
    )

    assert unsafe == set()
