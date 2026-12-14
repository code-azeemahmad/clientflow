import pytest
from helpers.extensions import create_extension_sql, drop_extension_sql
from helpers.functions import (
    DefinerFunction,
    create_definer_function_sql,
    grant_definer_select_sql,
)
from helpers.identifiers import checked_identifier
from helpers.rls import disable_rls_sql, enable_rls_sql


@pytest.mark.parametrize(
    "name", ["", "Firms", "firms; DROP TABLE users", "1firms", "public.firms", "a" * 64]
)
def test_checked_identifier_rejects_unsafe_names(name: str) -> None:
    with pytest.raises(ValueError, match="identifier"):
        checked_identifier(name)


def test_checked_identifier_accepts_plain_names() -> None:
    assert checked_identifier("audit_events") == "audit_events"


def test_enable_rls_enables_forces_and_fails_closed() -> None:
    statements = enable_rls_sql("clients")

    assert statements[0] == "ALTER TABLE clients ENABLE ROW LEVEL SECURITY"
    assert statements[1] == "ALTER TABLE clients FORCE ROW LEVEL SECURITY"
    assert "NULLIF(current_setting('app.current_firm', true), '')::uuid" in statements[2]
    assert "USING (firm_id = " in statements[2]
    assert "WITH CHECK (firm_id = " in statements[2]


def test_enable_rls_supports_firms_id_column() -> None:
    assert "USING (id = " in enable_rls_sql("firms", column="id")[2]


def test_rls_helpers_validate_identifiers() -> None:
    with pytest.raises(ValueError, match="identifier"):
        enable_rls_sql("clients", column="firm_id OR true")
    with pytest.raises(ValueError, match="identifier"):
        disable_rls_sql("clients; --")


def test_definer_function_sql_pins_search_path_owner_and_grants() -> None:
    function = DefinerFunction(
        name="memberships_for_user",
        arguments="p_user uuid",
        returns="TABLE (firm_id uuid, role text)",
        body="SELECT firm_id, role FROM memberships WHERE user_id = p_user",
    )

    grant_create, set_role, create, revoke, grant, reset, revoke_create = (
        create_definer_function_sql(function)
    )

    assert grant_create == "GRANT CREATE ON SCHEMA public TO clientflow_definer"
    assert set_role == "SET LOCAL ROLE clientflow_definer"
    assert "SECURITY DEFINER" in create
    assert "SET search_path = pg_catalog, public, pg_temp" in create
    assert revoke == "REVOKE ALL ON FUNCTION memberships_for_user(p_user uuid) FROM PUBLIC"
    assert grant == "GRANT EXECUTE ON FUNCTION memberships_for_user(p_user uuid) TO clientflow_app"
    assert reset == "RESET ROLE"
    assert revoke_create == "REVOKE CREATE ON SCHEMA public FROM clientflow_definer"


def test_definer_function_rejects_unsafe_name_and_body_quote() -> None:
    with pytest.raises(ValueError, match="identifier"):
        DefinerFunction(name="x; --", arguments="", returns="int", body="SELECT 1")
    with pytest.raises(ValueError, match="fn"):
        DefinerFunction(name="f", arguments="", returns="int", body="SELECT $fn$ 1 $fn$")


def test_grant_definer_select_validates_tables() -> None:
    assert grant_definer_select_sql("sessions", "memberships") == [
        "GRANT SELECT ON sessions, memberships TO clientflow_definer"
    ]
    with pytest.raises(ValueError, match="identifier"):
        grant_definer_select_sql("sessions, users")


@pytest.mark.parametrize(
    "arguments",
    [
        "p_limit int DEFAULT 10",
        "p_limit int = 10",
        "OUT n int",
        "INOUT n int",
        "VARIADIC ids uuid[]",
    ],
)
def test_definer_function_rejects_arguments_unusable_in_grant_and_drop(arguments: str) -> None:
    with pytest.raises(ValueError, match="plain IN parameters"):
        DefinerFunction(name="f", arguments=arguments, returns="int", body="SELECT 1")


def test_extension_sql_is_plain_create_and_drop() -> None:
    assert create_extension_sql("citext") == "CREATE EXTENSION citext SCHEMA public"
    assert drop_extension_sql("pg_trgm") == "DROP EXTENSION pg_trgm"


def test_extension_helpers_validate_names() -> None:
    with pytest.raises(ValueError, match="identifier"):
        create_extension_sql("citext; DROP TABLE users")
