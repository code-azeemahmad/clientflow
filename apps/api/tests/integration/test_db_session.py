from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import InvalidRequestError

from app.core.db import system_session, tenant_session
from tests.support import PostgresUrls, insert_note, notes

CURRENT_FIRM = text("SELECT current_setting('app.current_firm', true)")
BACKEND_PID = text("SELECT pg_backend_pid()")


class _BoomError(Exception):
    pass


def test_app_connects_as_app_role(app_database: PostgresUrls) -> None:
    with system_session() as db:
        assert db.execute(text("SELECT current_user")).scalar_one() == "clientflow_app"


def test_tenant_session_sets_current_firm(app_database: PostgresUrls) -> None:
    firm_id = uuid4()

    with tenant_session(firm_id) as db:
        assert db.execute(CURRENT_FIRM).scalar_one() == str(firm_id)


def test_tenant_setting_does_not_outlive_the_transaction(app_database: PostgresUrls) -> None:
    with tenant_session(uuid4()) as db:
        first_pid = db.execute(BACKEND_PID).scalar_one()

    with system_session() as db:
        # Same pooled connection, new transaction: the transaction-local setting is gone.
        assert db.execute(BACKEND_PID).scalar_one() == first_pid
        assert db.execute(CURRENT_FIRM).scalar_one() in (None, "")


def test_system_session_has_no_firm(app_database: PostgresUrls) -> None:
    with system_session() as db:
        assert db.execute(CURRENT_FIRM).scalar_one() in (None, "")


def test_tenant_session_rejects_non_uuid(app_database: PostgresUrls) -> None:
    with pytest.raises(TypeError), tenant_session(str(uuid4())):  # type: ignore[arg-type]
        pass


def test_tenant_session_commits_on_success(app_database: PostgresUrls, tenant_table: str) -> None:
    firm_id = uuid4()

    with tenant_session(firm_id) as db:
        insert_note(db, tenant_table, firm_id, "kept")

    with tenant_session(firm_id) as db:
        assert notes(db, tenant_table) == ["kept"]


def test_tenant_session_rolls_back_on_exception(
    app_database: PostgresUrls, tenant_table: str
) -> None:
    firm_id = uuid4()

    with pytest.raises(_BoomError), tenant_session(firm_id) as db:
        insert_note(db, tenant_table, firm_id, "discarded")
        raise _BoomError

    with tenant_session(firm_id) as db:
        assert notes(db, tenant_table) == []


def test_no_statement_runs_after_a_commit_inside_the_block(
    app_database: PostgresUrls, tenant_table: str
) -> None:
    firm_id = uuid4()

    # The block owns the transaction: after a stray commit nothing can run unscoped.
    with pytest.raises(InvalidRequestError), tenant_session(firm_id) as db:
        insert_note(db, tenant_table, firm_id, "committed")
        db.commit()
        insert_note(db, tenant_table, firm_id, "never")

    with tenant_session(firm_id) as db:
        assert notes(db, tenant_table) == ["committed"]


def test_session_level_firm_on_a_pooled_connection_is_overridden(
    app_database: PostgresUrls, tenant_table: str
) -> None:
    victim = uuid4()
    with tenant_session(victim) as db:
        insert_note(db, tenant_table, victim, "private")

    # e.g. injected SQL pins a firm for the rest of the connection's life
    with system_session() as db:
        db.execute(text("SELECT set_config('app.current_firm', :f, false)"), {"f": str(victim)})

    with system_session() as db:
        assert db.execute(CURRENT_FIRM).scalar_one() == ""
        assert notes(db, tenant_table) == []
    with tenant_session(uuid4()) as db:
        assert notes(db, tenant_table) == []
