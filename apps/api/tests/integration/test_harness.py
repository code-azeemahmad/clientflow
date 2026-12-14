"""The test harness itself: per-test rollback as clientflow_app, Valkey isolation."""

import pytest
import redis
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import ProgrammingError

from app.core.config import get_settings
from app.core.db import system_session, tenant_session
from tests.factories import make_firm
from tests.support import rolled_back_sessions


def test_db_fixture_runs_as_the_app_role_with_rls(db: Connection) -> None:
    firm = make_firm()

    with tenant_session(firm) as session:
        role = session.execute(text("SELECT current_user")).scalar_one()
        own = session.execute(text("SELECT id FROM firms")).scalars().all()
    with system_session() as session:
        without_firm = session.execute(text("SELECT id FROM firms")).scalars().all()

    assert role == "clientflow_app"
    assert own == [firm]
    assert without_firm == []


def test_rolled_back_sessions_leave_nothing_behind(
    app_engine: Engine, superuser_db: Engine
) -> None:
    with rolled_back_sessions(app_engine) as connection:
        firm = make_firm()
        connection.execute(
            text("SELECT set_config('app.current_firm', :f, true)"), {"f": str(firm)}
        )
        inside = connection.execute(text("SELECT count(*) FROM firms")).scalar_one()

    with superuser_db.connect() as check:
        leftover = check.execute(
            text("SELECT count(*) FROM firms WHERE id = :f"), {"f": firm}
        ).scalar_one()

    assert (inside, leftover) == (1, 0)


@pytest.mark.usefixtures("db")
def test_writes_are_invisible_to_other_connections(superuser_db: Engine) -> None:
    firm = make_firm()

    with superuser_db.connect() as connection:
        seen = connection.execute(
            text("SELECT count(*) FROM firms WHERE id = :f"), {"f": firm}
        ).scalar_one()

    assert seen == 0


@pytest.mark.usefixtures("db")
def test_a_failed_session_block_rolls_back_only_itself() -> None:
    firm = make_firm()

    with pytest.raises(ProgrammingError), tenant_session(firm) as session:
        session.execute(text("UPDATE firms SET name = 'Renamed'"))
        session.execute(text("SELECT nextval('audit_events_id_seq')"))  # permission denied

    with tenant_session(firm) as session:
        name = session.execute(text("SELECT name FROM firms")).scalar_one()
    assert name == "Acme Accounting"


def test_valkey_client_is_empty_and_configures_the_app(valkey_client: redis.Redis) -> None:
    assert valkey_client.dbsize() == 0
    valkey_client.set("probe", "1")

    assert valkey_client.get("probe") == b"1"
    url = get_settings().valkey_url
    assert url is not None
    assert redis.Redis.from_url(url.get_secret_value()).ping()


def test_valkey_requires_the_password(valkey: str) -> None:
    anonymous = "redis://" + valkey.split("@", 1)[1]
    with pytest.raises(redis.AuthenticationError):
        redis.Redis.from_url(anonymous).ping()
