"""Schema shape of every migration, and the 0001 identity/firm/audit tables as clientflow_app
(docs/database.md §3-4). The 0005 core-domain tables: test_core_domain_schema.py.

Behaviour tests use the `db` fixture (rolled back); schema-wide RLS/definer checks live in
tests/security/test_rls_enforced.py."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import CheckConstraint, Engine, create_engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

import app.models  # noqa: F401  # registers every model
from app.core.db import Base, system_session, tenant_session
from app.modules.outbox.models import OutboxMessage
from tests.factories import (
    make_audit_event,
    make_classification,
    make_client,
    make_firm,
    make_membership,
    make_notification,
    make_portal_link,
    make_portal_session,
    make_request,
    make_request_item,
    make_series,
    make_staff_session,
    make_template,
    make_template_item,
    make_upload,
    make_user,
)
from tests.support import PostgresUrls

RLS_TABLES = {
    "firms",
    "memberships",
    "audit_events",
    "clients",
    "checklist_templates",
    "template_items",
    "request_series",
    "document_requests",
    "request_items",
    "notifications",
    "portal_links",
    "portal_sessions",
    "uploads",
    "email_messages",
    "classifications",
}
GLOBAL_TABLES = {"users", "sessions", "auth_tokens", "mfa_recovery_codes", "webhook_events"}
# Rows a firm hard delete must remove (test_hard_deleting_a_firm_removes_its_rows).
CASCADED_TABLES = (
    "memberships",
    "audit_events",
    "sessions",
    "clients",
    "checklist_templates",
    "template_items",
    "request_series",
    "document_requests",
    "request_items",
    "notifications",
    "portal_links",
    "portal_sessions",
    "uploads",
    "email_messages",
    "classifications",
)
DEFINER_FUNCTIONS = {
    "resolve_session",
    "memberships_for_user",
    "due_recurrences",
    "resolve_portal_token",
    "resolve_portal_session",
    "stale_pending_uploads",
    "expired_portal_sessions",
    "stuck_scanning_uploads",
    "undeleted_upload_objects",
    "stale_queued_emails",
    "due_reminder_requests",
}


@pytest.fixture
def owner_db(migrated_database: PostgresUrls) -> Iterator[Engine]:
    engine = create_engine(migrated_database.owner)
    yield engine
    engine.dispose()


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


def test_definer_functions_exist_and_are_executable_by_the_app(owner_db: Engine) -> None:
    """Ownership, search_path and PUBLIC lockdown: tests/security/test_rls_enforced.py."""
    with owner_db.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT p.proname, p.prosecdef,"
                " has_function_privilege('clientflow_app', p.oid, 'EXECUTE') AS app"
                " FROM pg_proc AS p WHERE p.proname = ANY(:names)"
            ),
            {"names": list(DEFINER_FUNCTIONS)},
        ).all()

    assert {(row.proname, row.prosecdef, row.app) for row in rows} == {
        (name, True, True) for name in DEFINER_FUNCTIONS
    }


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

    assert readable == {
        "sessions",
        "memberships",
        "firms",
        "request_series",
        "document_requests",
        "portal_links",
        "portal_sessions",
        "uploads",
        "clients",
        "email_messages",
    }


# --- firms and memberships (RLS) --------------------------------------------------------------


@pytest.mark.usefixtures("db")
def test_a_firm_sees_only_itself() -> None:
    firm_a, firm_b = make_firm(), make_firm()

    with tenant_session(firm_a) as db:
        visible = db.execute(text("SELECT id FROM firms")).scalars().all()
    with system_session() as db:
        visible_without_firm = db.execute(text("SELECT id FROM firms")).scalars().all()

    assert visible == [firm_a]
    assert firm_b not in visible
    assert visible_without_firm == []


@pytest.mark.usefixtures("db")
def test_a_firm_cannot_be_created_for_another_tenant() -> None:
    firm_a = make_firm()

    with pytest.raises(ProgrammingError, match="row-level security"), tenant_session(firm_a) as db:
        db.execute(
            text("INSERT INTO firms (id, name, slug) VALUES (:id, 'Other', :slug)"),
            {"id": uuid4(), "slug": f"other-{uuid4().hex[:12]}"},
        )


@pytest.mark.usefixtures("db")
def test_memberships_are_isolated_by_firm() -> None:
    firm_a, firm_b = make_firm(), make_firm()
    user = make_user()
    make_membership(firm_a, user)
    make_membership(firm_b, user, role="staff")

    with tenant_session(firm_a) as db:
        firms_seen = db.execute(text("SELECT firm_id FROM memberships")).scalars().all()

    assert firms_seen == [firm_a]


@pytest.mark.usefixtures("db")
def test_memberships_for_user_lists_every_live_firm() -> None:
    firm_a, firm_b, deleted = make_firm(), make_firm(), make_firm()
    user, other_user = make_user(), make_user()
    make_membership(firm_a, user)
    make_membership(firm_b, user, role="staff")
    make_membership(deleted, user)
    make_membership(firm_a, other_user)
    with tenant_session(deleted) as db:
        db.execute(text("UPDATE firms SET deleted_at = now()"))

    with system_session() as db:
        rows = db.execute(text("SELECT * FROM memberships_for_user(:u)"), {"u": user}).all()

    assert {(row.firm_id, row.role) for row in rows} == {(firm_a, "owner"), (firm_b, "staff")}


@pytest.mark.usefixtures("db")
def test_membership_role_and_uniqueness_are_enforced() -> None:
    firm, user = make_firm(), make_user()
    make_membership(firm, user)

    with pytest.raises(IntegrityError, match="uq_memberships_firm_id_user_id"):
        make_membership(firm, user, role="staff")
    with pytest.raises(IntegrityError, match="ck_memberships_role"):
        make_membership(firm, make_user(), role="admin")


@pytest.mark.usefixtures("db")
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
        make_firm(**overrides)


# --- users (citext) ---------------------------------------------------------------------------


@pytest.mark.usefixtures("db")
def test_user_email_is_case_insensitive_and_unique() -> None:
    local = uuid4().hex[:12]
    user = make_user(f"Jane.{local}@Example.com")

    with system_session() as db:
        found = db.execute(
            text("SELECT id FROM users WHERE email = :e"), {"e": f"jane.{local}@example.COM"}
        ).scalar_one()
    assert found == user

    with pytest.raises(IntegrityError, match="uq_users_email"):
        make_user(f"JANE.{local}@example.com")


# --- sessions (resolve_session) ---------------------------------------------------------------


def _resolve(db: Session, token_hash: bytes) -> list[tuple[object, ...]]:
    return [
        tuple(row)
        for row in db.execute(text("SELECT * FROM resolve_session(:h)"), {"h": token_hash})
    ]


@pytest.mark.usefixtures("db")
def test_resolve_session_returns_only_live_sessions() -> None:
    firm, user = make_firm(), make_user()
    make_membership(firm, user)
    now = datetime.now(UTC)
    live = make_staff_session(firm, user)
    revoked = make_staff_session(firm, user, revoked_at=now)
    expired = make_staff_session(firm, user, expires_at=now - timedelta(seconds=1))
    deleted_firm = make_firm()
    make_membership(deleted_firm, user)
    of_deleted_firm = make_staff_session(deleted_firm, user)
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


@pytest.mark.usefixtures("db")
def test_audit_events_are_insertable_and_isolated() -> None:
    firm_a, firm_b = make_firm(), make_firm()
    make_audit_event(firm_a, "firm.created")
    make_audit_event(firm_b, "firm.created")

    with tenant_session(firm_a) as db:
        rows = db.execute(text("SELECT firm_id, action, metadata FROM audit_events")).all()

    assert [tuple(row) for row in rows] == [(firm_a, "firm.created", {})]


@pytest.mark.usefixtures("db")
@pytest.mark.parametrize(
    "statement", ["UPDATE audit_events SET action = 'x'", "DELETE FROM audit_events"]
)
def test_audit_events_cannot_be_changed_by_the_app(statement: str) -> None:
    firm = make_firm()
    make_audit_event(firm, "firm.created")

    with pytest.raises(ProgrammingError, match="permission denied"), tenant_session(firm) as db:
        db.execute(text(statement))


# --- cascades ---------------------------------------------------------------------------------


@pytest.mark.usefixtures("db")
def test_app_cannot_hard_delete_a_firm() -> None:
    """D-28: a hard delete would cascade the firm's audit trail; the app only soft-deletes."""
    firm = make_firm()

    with pytest.raises(ProgrammingError, match="permission denied"), tenant_session(firm) as db:
        db.execute(text("DELETE FROM firms WHERE id = :f"), {"f": firm})


def test_hard_deleting_a_firm_removes_its_rows(migrated_app: PostgresUrls) -> None:
    """The maintenance path (P7) hard-deletes; here the superuser stands in for it."""
    firm, user = make_firm(), make_user()
    make_membership(firm, user)
    make_audit_event(firm, "firm.created")
    make_staff_session(firm, user)
    client = make_client(firm)
    template = make_template(firm)
    make_template_item(firm, template)
    series = make_series(firm, client, template_id=template)
    request = make_request(
        firm, client, created_by=user, series_id=series, period_start=date(2026, 4, 1)
    )
    item = make_request_item(firm, request)
    make_notification(firm, user)
    link = make_portal_link(firm, request)
    make_portal_session(firm, request, link_id=link)
    make_portal_session(firm, request, created_by_staff=user)
    make_classification(firm, make_upload(firm, request, item))
    with tenant_session(firm) as db:
        db.add(
            OutboxMessage(
                firm_id=firm,
                request_id=request,
                client_id=client,
                to_email="client@example.com",
                kind="request_initial",
                template_name="request_initial",
                idempotency_key=f"test:{request}",
                subject="Documents needed",
            )
        )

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
                for table in CASCADED_TABLES
            }
    finally:
        superuser.dispose()

    # Composite FKs without ON DELETE (request -> client) are checked at the end of the
    # statement, after the firm cascade has removed both sides; SET NULL (template_id) on a
    # series being deleted in the same cascade is harmless.
    assert left == dict.fromkeys(CASCADED_TABLES, 0)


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


@pytest.mark.usefixtures("db")
def test_resolve_session_requires_a_current_membership_and_live_demo() -> None:
    firm, user = make_firm(), make_user()
    make_membership(firm, user)
    removed = make_staff_session(firm, user)
    with tenant_session(firm) as db:
        db.execute(text("DELETE FROM memberships WHERE user_id = :u"), {"u": user})
    demo = make_firm(is_demo=True, demo_expires_at=datetime.now(UTC) + timedelta(hours=1))
    make_membership(demo, user)
    demo_session = make_staff_session(demo, user)
    with tenant_session(demo) as db:
        db.execute(text("UPDATE firms SET demo_expires_at = now() - interval '1 second'"))

    with system_session() as db:
        assert _resolve(db, removed) == []
        assert _resolve(db, demo_session) == []


@pytest.mark.usefixtures("db")
def test_session_token_hash_is_unique_and_sha256_sized() -> None:
    firm, user = make_firm(), make_user()
    make_membership(firm, user)
    token_hash = make_staff_session(firm, user)

    with pytest.raises(IntegrityError, match="uq_sessions_token_hash"):
        make_staff_session(firm, user, token_hash=token_hash)
    with pytest.raises(IntegrityError, match="ck_sessions_token_hash_sha256"):
        make_staff_session(firm, user, token_hash=b"raw-token-by-mistake")


def _insert_token(**values: object) -> None:
    row = {"purpose": "verify_email", "token_hash": sha256(uuid4().bytes).digest()}
    row |= {"expires_at": datetime.now(UTC) + timedelta(days=1)} | values
    columns = ", ".join(row)
    placeholders = ", ".join(f":{key}" for key in row)
    with system_session() as db:
        db.execute(text(f"INSERT INTO auth_tokens ({columns}) VALUES ({placeholders})"), row)  # noqa: S608


@pytest.mark.usefixtures("db")
def test_auth_token_shape_is_enforced_per_purpose() -> None:
    firm, user = make_firm(), make_user()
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


@pytest.mark.usefixtures("db")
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


@pytest.mark.usefixtures("db")
def test_deleting_a_user_removes_sessions_and_recovery_codes() -> None:
    firm, user = make_firm(), make_user()
    make_membership(firm, user)
    token_hash = make_staff_session(firm, user)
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


@pytest.mark.usefixtures("db")
def test_audit_events_reject_other_firms_and_unknown_actors() -> None:
    firm_a, firm_b = make_firm(), make_firm()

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


@pytest.mark.usefixtures("db")
def test_app_cannot_draw_audit_ids_from_the_sequence() -> None:
    with pytest.raises(ProgrammingError, match="permission denied"), system_session() as db:
        db.execute(text("SELECT nextval('audit_events_id_seq')"))
