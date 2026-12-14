"""Migration 0001: identity, firms and audit tables as clientflow_app (docs/database.md §3-4)."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import cast
from uuid import UUID, uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import CheckConstraint, Engine, create_engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

import app.models  # noqa: F401  # registers every model
from app.core.db import Base, system_session, tenant_session
from tests.support import PostgresUrls

RLS_TABLES = {"firms", "memberships", "audit_events"}
GLOBAL_TABLES = {"users", "sessions", "auth_tokens", "mfa_recovery_codes", "webhook_events"}
DEFINER_FUNCTIONS = {"resolve_session", "memberships_for_user"}


@pytest.fixture
def owner_db(migrated_database: PostgresUrls) -> Iterator[Engine]:
    engine = create_engine(migrated_database.owner)
    yield engine
    engine.dispose()


def _new_firm(**overrides: object) -> UUID:
    """Sign-up flow: the firm id is chosen first, then inserted inside its own tenant session."""
    firm_id = uuid4()
    values = {"id": firm_id, "name": "Acme Accounting", "slug": f"acme-{firm_id.hex[:12]}"}
    values.update(overrides)
    columns = ", ".join(values)
    placeholders = ", ".join(f":{key}" for key in values)
    with tenant_session(firm_id) as db:
        db.execute(text(f"INSERT INTO firms ({columns}) VALUES ({placeholders})"), values)  # noqa: S608
    return firm_id


def _new_user(email: str | None = None) -> UUID:
    with system_session() as db:
        return db.execute(
            text("INSERT INTO users (email, full_name) VALUES (:email, 'Jane Doe') RETURNING id"),
            {"email": email or f"user-{uuid4().hex[:12]}@example.com"},
        ).scalar_one()


def _add_member(firm_id: UUID, user_id: UUID, role: str = "owner") -> None:
    with tenant_session(firm_id) as db:
        db.execute(
            text("INSERT INTO memberships (firm_id, user_id, role) VALUES (:f, :u, :r)"),
            {"f": firm_id, "u": user_id, "r": role},
        )


def _new_session(firm_id: UUID, user_id: UUID, **overrides: object) -> bytes:
    token_hash = sha256(uuid4().bytes).digest()
    values: dict[str, object] = {
        "user_id": user_id,
        "firm_id": firm_id,
        "token_hash": token_hash,
        "expires_at": datetime.now(UTC) + timedelta(days=7),
        "revoked_at": None,
    }
    values.update(overrides)
    with system_session() as db:
        db.execute(
            text(
                "INSERT INTO sessions (user_id, firm_id, token_hash, expires_at, revoked_at)"
                " VALUES (:user_id, :firm_id, :token_hash, :expires_at, :revoked_at)"
            ),
            values,
        )
    return cast(bytes, values["token_hash"])


# --- schema shape -----------------------------------------------------------------------------


def test_models_match_the_migrated_schema(owner_db: Engine) -> None:
    with owner_db.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_server_default": True})
        diff = compare_metadata(context, Base.metadata)

    assert diff == []


def test_rls_is_enabled_and_forced_on_tenant_tables_only(owner_db: Engine) -> None:
    with owner_db.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class"
                " WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'"
                " AND relname <> 'alembic_version'"
            )
        ).all()

    flags = {row.relname: (row.relrowsecurity, row.relforcerowsecurity) for row in rows}
    assert flags == {table: (True, True) for table in RLS_TABLES} | {
        table: (False, False) for table in GLOBAL_TABLES
    }


def test_definer_functions_are_locked_down(owner_db: Engine) -> None:
    with owner_db.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT p.proname, pg_get_userbyid(p.proowner) AS owner, p.prosecdef,"
                " p.proconfig, has_function_privilege('clientflow_app', p.oid, 'EXECUTE') AS app,"
                " has_function_privilege('public', p.oid, 'EXECUTE') AS public"
                " FROM pg_proc AS p WHERE p.proname = ANY(:names)"
            ),
            {"names": list(DEFINER_FUNCTIONS)},
        ).all()

    assert {row.proname for row in rows} == DEFINER_FUNCTIONS
    for row in rows:
        assert row.owner == "clientflow_definer"
        assert row.prosecdef
        assert row.proconfig == ["search_path=pg_catalog, public, pg_temp"]
        assert row.app
        assert not row.public


def test_definer_reads_only_the_tables_its_functions_need(owner_db: Engine) -> None:
    with owner_db.connect() as connection:
        readable = {
            table
            for table in RLS_TABLES | GLOBAL_TABLES
            if connection.execute(
                text("SELECT has_table_privilege('clientflow_definer', :t, 'SELECT')"),
                {"t": table},
            ).scalar_one()
        }

    assert readable == {"sessions", "memberships", "firms"}


# --- firms and memberships (RLS) --------------------------------------------------------------


@pytest.mark.usefixtures("migrated_app")
def test_a_firm_sees_only_itself() -> None:
    firm_a, firm_b = _new_firm(), _new_firm()

    with tenant_session(firm_a) as db:
        visible = db.execute(text("SELECT id FROM firms")).scalars().all()
    with system_session() as db:
        visible_without_firm = db.execute(text("SELECT id FROM firms")).scalars().all()

    assert visible == [firm_a]
    assert firm_b not in visible
    assert visible_without_firm == []


@pytest.mark.usefixtures("migrated_app")
def test_a_firm_cannot_be_created_for_another_tenant() -> None:
    firm_a = _new_firm()

    with pytest.raises(ProgrammingError, match="row-level security"), tenant_session(firm_a) as db:
        db.execute(
            text("INSERT INTO firms (id, name, slug) VALUES (:id, 'Other', :slug)"),
            {"id": uuid4(), "slug": f"other-{uuid4().hex[:12]}"},
        )


@pytest.mark.usefixtures("migrated_app")
def test_memberships_are_isolated_by_firm() -> None:
    firm_a, firm_b = _new_firm(), _new_firm()
    user = _new_user()
    _add_member(firm_a, user)
    _add_member(firm_b, user, role="staff")

    with tenant_session(firm_a) as db:
        firms_seen = db.execute(text("SELECT firm_id FROM memberships")).scalars().all()

    assert firms_seen == [firm_a]


@pytest.mark.usefixtures("migrated_app")
def test_memberships_for_user_lists_every_live_firm() -> None:
    firm_a, firm_b, deleted = _new_firm(), _new_firm(), _new_firm()
    user, other_user = _new_user(), _new_user()
    _add_member(firm_a, user)
    _add_member(firm_b, user, role="staff")
    _add_member(deleted, user)
    _add_member(firm_a, other_user)
    with tenant_session(deleted) as db:
        db.execute(text("UPDATE firms SET deleted_at = now()"))

    with system_session() as db:
        rows = db.execute(text("SELECT * FROM memberships_for_user(:u)"), {"u": user}).all()

    assert {(row.firm_id, row.role) for row in rows} == {(firm_a, "owner"), (firm_b, "staff")}


@pytest.mark.usefixtures("migrated_app")
def test_membership_role_and_uniqueness_are_enforced() -> None:
    firm, user = _new_firm(), _new_user()
    _add_member(firm, user)

    with pytest.raises(IntegrityError, match="uq_memberships_firm_id_user_id"):
        _add_member(firm, user, role="staff")
    with pytest.raises(IntegrityError, match="ck_memberships_role"):
        _add_member(firm, _new_user(), role="admin")


@pytest.mark.usefixtures("migrated_app")
@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"is_demo": True}, "ck_firms_demo_expiry"),
        ({"ai_confidence_threshold": 1}, "ck_firms_ai_confidence_threshold_range"),
        ({"retention_months": 36}, "ck_firms_retention_months_range"),
        ({"plan_code": "enterprise"}, "ck_firms_plan_code"),
        ({"name": ""}, "ck_firms_name_length"),
    ],
)
def test_firm_check_constraints(overrides: dict[str, object], constraint: str) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        _new_firm(**overrides)


# --- users (citext) ---------------------------------------------------------------------------


@pytest.mark.usefixtures("migrated_app")
def test_user_email_is_case_insensitive_and_unique() -> None:
    local = uuid4().hex[:12]
    user = _new_user(f"Jane.{local}@Example.com")

    with system_session() as db:
        found = db.execute(
            text("SELECT id FROM users WHERE email = :e"), {"e": f"jane.{local}@example.COM"}
        ).scalar_one()
    assert found == user

    with pytest.raises(IntegrityError, match="uq_users_email"):
        _new_user(f"JANE.{local}@example.com")


# --- sessions (resolve_session) ---------------------------------------------------------------


def _resolve(db: Session, token_hash: bytes) -> list[tuple[object, ...]]:
    return [
        tuple(row)
        for row in db.execute(text("SELECT * FROM resolve_session(:h)"), {"h": token_hash})
    ]


@pytest.mark.usefixtures("migrated_app")
def test_resolve_session_returns_only_live_sessions() -> None:
    firm, user = _new_firm(), _new_user()
    _add_member(firm, user)
    now = datetime.now(UTC)
    live = _new_session(firm, user)
    revoked = _new_session(firm, user, revoked_at=now)
    expired = _new_session(firm, user, expires_at=now - timedelta(seconds=1))
    deleted_firm = _new_firm()
    _add_member(deleted_firm, user)
    of_deleted_firm = _new_session(deleted_firm, user)
    with tenant_session(deleted_firm) as db:
        db.execute(text("UPDATE firms SET deleted_at = now()"))

    with system_session() as db:
        resolved = db.execute(text("SELECT * FROM resolve_session(:h)"), {"h": live}).one()
        dead = [
            _resolve(db, token_hash)
            for token_hash in (revoked, expired, of_deleted_firm, b"\x00" * 32)
        ]

    assert (resolved.user_id, resolved.firm_id, resolved.mfa_verified) == (user, firm, False)
    assert resolved.session_id is not None
    assert dead == [[], [], [], []]


# --- audit_events (append-only, RLS) ----------------------------------------------------------


def _audit(firm_id: UUID, action: str) -> None:
    with tenant_session(firm_id) as db:
        db.execute(
            text(
                "INSERT INTO audit_events (firm_id, actor_kind, action, entity_type)"
                " VALUES (:f, 'system', :a, 'firm')"
            ),
            {"f": firm_id, "a": action},
        )


@pytest.mark.usefixtures("migrated_app")
def test_audit_events_are_insertable_and_isolated() -> None:
    firm_a, firm_b = _new_firm(), _new_firm()
    _audit(firm_a, "firm.created")
    _audit(firm_b, "firm.created")

    with tenant_session(firm_a) as db:
        rows = db.execute(text("SELECT firm_id, action, metadata FROM audit_events")).all()

    assert [tuple(row) for row in rows] == [(firm_a, "firm.created", {})]


@pytest.mark.usefixtures("migrated_app")
@pytest.mark.parametrize(
    "statement", ["UPDATE audit_events SET action = 'x'", "DELETE FROM audit_events"]
)
def test_audit_events_cannot_be_changed_by_the_app(statement: str) -> None:
    firm = _new_firm()
    _audit(firm, "firm.created")

    with pytest.raises(ProgrammingError, match="permission denied"), tenant_session(firm) as db:
        db.execute(text(statement))


# --- cascades ---------------------------------------------------------------------------------


@pytest.mark.usefixtures("migrated_app")
def test_app_cannot_hard_delete_a_firm() -> None:
    """D-28: a hard delete would cascade the firm's audit trail; the app only soft-deletes."""
    firm = _new_firm()

    with pytest.raises(ProgrammingError, match="permission denied"), tenant_session(firm) as db:
        db.execute(text("DELETE FROM firms WHERE id = :f"), {"f": firm})


def test_hard_deleting_a_firm_removes_its_rows(migrated_app: PostgresUrls) -> None:
    """The maintenance path (P7) hard-deletes; here the superuser stands in for it."""
    firm, user = _new_firm(), _new_user()
    _add_member(firm, user)
    _audit(firm, "firm.created")
    _new_session(firm, user)

    # FK cascades run as the table owner, so they remove audit rows although the app has no
    # DELETE on audit_events (docs/security.md §2, D-28).
    superuser = create_engine(migrated_app.superuser)  # bypasses RLS: sees every firm's rows
    try:
        with superuser.begin() as connection:
            connection.execute(text("DELETE FROM firms WHERE id = :f"), {"f": firm})
        with superuser.connect() as connection:
            left = {
                table: connection.execute(
                    text(f"SELECT count(*) FROM {table} WHERE firm_id = :f"),  # noqa: S608
                    {"f": firm},
                ).scalar_one()
                for table in ("memberships", "audit_events", "sessions")
            }
    finally:
        superuser.dispose()

    assert left == {"memberships": 0, "audit_events": 0, "sessions": 0}


# --- review hardening: checks the drift test cannot see, extra revokes ------------------------


def _metadata_check_names() -> set[str]:
    names = set()
    for table in Base.metadata.tables.values():
        for constraint in table.constraints:
            if isinstance(constraint, CheckConstraint) and constraint.name:
                name = str(constraint.name)
                names.add(name if name.startswith("ck_") else f"ck_{table.name}_{name}")
    return names


def test_check_constraints_match_the_models(owner_db: Engine) -> None:
    """compare_metadata ignores CHECK constraints: compare their names separately."""
    with owner_db.connect() as connection:
        in_database = set(
            connection.execute(
                text(
                    "SELECT conname FROM pg_constraint WHERE contype = 'c'"
                    " AND connamespace = 'public'::regnamespace"
                )
            ).scalars()
        )

    assert in_database == _metadata_check_names()


@pytest.mark.usefixtures("migrated_app")
def test_resolve_session_requires_a_current_membership_and_live_demo() -> None:
    firm, user = _new_firm(), _new_user()
    _add_member(firm, user)
    removed = _new_session(firm, user)
    with tenant_session(firm) as db:
        db.execute(text("DELETE FROM memberships WHERE user_id = :u"), {"u": user})
    demo = _new_firm(is_demo=True, demo_expires_at=datetime.now(UTC) + timedelta(hours=1))
    _add_member(demo, user)
    demo_session = _new_session(demo, user)
    with tenant_session(demo) as db:
        db.execute(text("UPDATE firms SET demo_expires_at = now() - interval '1 second'"))

    with system_session() as db:
        assert _resolve(db, removed) == []
        assert _resolve(db, demo_session) == []


@pytest.mark.usefixtures("migrated_app")
def test_session_token_hash_is_unique_and_sha256_sized() -> None:
    firm, user = _new_firm(), _new_user()
    _add_member(firm, user)
    token_hash = _new_session(firm, user)

    with pytest.raises(IntegrityError, match="uq_sessions_token_hash"):
        _new_session(firm, user, token_hash=token_hash)
    with pytest.raises(IntegrityError, match="ck_sessions_token_hash_sha256"):
        _new_session(firm, user, token_hash=b"raw-token-by-mistake")


def _insert_token(**values: object) -> None:
    row = {"purpose": "verify_email", "token_hash": sha256(uuid4().bytes).digest()}
    row |= {"expires_at": datetime.now(UTC) + timedelta(days=1)} | values
    columns = ", ".join(row)
    placeholders = ", ".join(f":{key}" for key in row)
    with system_session() as db:
        db.execute(text(f"INSERT INTO auth_tokens ({columns}) VALUES ({placeholders})"), row)  # noqa: S608


@pytest.mark.usefixtures("migrated_app")
def test_auth_token_shape_is_enforced_per_purpose() -> None:
    firm, user = _new_firm(), _new_user()
    _insert_token(user_id=user)
    _insert_token(purpose="invite", firm_id=firm, email="new@example.com", role="staff")

    with pytest.raises(IntegrityError, match="ck_auth_tokens_user_fields"):
        _insert_token(purpose="reset_password")
    with pytest.raises(IntegrityError, match="ck_auth_tokens_invite_fields"):
        _insert_token(purpose="invite", firm_id=firm, email="new@example.com")
    with pytest.raises(IntegrityError, match="ck_auth_tokens_purpose"):
        _insert_token(purpose="login", user_id=user)
    with pytest.raises(IntegrityError, match="ck_auth_tokens_token_hash_sha256"):
        _insert_token(user_id=user, token_hash=b"short")


@pytest.mark.usefixtures("migrated_app")
def test_webhook_events_are_idempotent_and_not_deletable() -> None:
    event = {"p": "paddle", "e": f"evt_{uuid4().hex}"}
    insert = text(
        "INSERT INTO webhook_events (provider, event_id, event_type, payload)"
        " VALUES (:p, :e, 'subscription.updated', '{}')"
    )
    with system_session() as db:
        db.execute(insert, event)

    with (
        pytest.raises(IntegrityError, match="uq_webhook_events_provider_event_id"),
        system_session() as db,
    ):
        db.execute(insert, event)
    with pytest.raises(ProgrammingError, match="permission denied"), system_session() as db:
        db.execute(text("DELETE FROM webhook_events WHERE event_id = :e"), event)


@pytest.mark.usefixtures("migrated_app")
def test_deleting_a_user_removes_sessions_and_recovery_codes() -> None:
    firm, user = _new_firm(), _new_user()
    _add_member(firm, user)
    token_hash = _new_session(firm, user)
    with system_session() as db:
        db.execute(
            text("INSERT INTO mfa_recovery_codes (user_id, code_hash) VALUES (:u, :h)"),
            {"u": user, "h": sha256(b"code").digest()},
        )
        db.execute(text("DELETE FROM users WHERE id = :u"), {"u": user})

    with system_session() as db:
        codes = db.execute(
            text("SELECT count(*) FROM mfa_recovery_codes WHERE user_id = :u"), {"u": user}
        ).scalar_one()
        assert _resolve(db, token_hash) == []
        sessions = db.execute(
            text("SELECT count(*) FROM sessions WHERE user_id = :u"), {"u": user}
        ).scalar_one()

    assert (codes, sessions) == (0, 0)


@pytest.mark.usefixtures("migrated_app")
def test_audit_events_reject_other_firms_and_unknown_actors() -> None:
    firm_a, firm_b = _new_firm(), _new_firm()

    with pytest.raises(ProgrammingError, match="row-level security"), tenant_session(firm_a) as db:
        db.execute(
            text(
                "INSERT INTO audit_events (firm_id, actor_kind, action, entity_type)"
                " VALUES (:f, 'system', 'x', 'firm')"
            ),
            {"f": firm_b},
        )
    with (
        pytest.raises(IntegrityError, match="ck_audit_events_actor_kind"),
        tenant_session(firm_a) as db,
    ):
        db.execute(
            text(
                "INSERT INTO audit_events (firm_id, actor_kind, action, entity_type)"
                " VALUES (:f, 'robot', 'x', 'firm')"
            ),
            {"f": firm_a},
        )


@pytest.mark.usefixtures("migrated_app")
def test_app_cannot_draw_audit_ids_from_the_sequence() -> None:
    with pytest.raises(ProgrammingError, match="permission denied"), system_session() as db:
        db.execute(text("SELECT nextval('audit_events_id_seq')"))
