"""audit.service.record (T1.8): inserts in the caller's transaction, append-only, tenant-safe."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.core.db import system_session, tenant_session
from app.core.logging import REDACTED
from app.core.request_context import RequestMeta
from app.modules.audit import service as audit
from app.modules.audit.actions import AuditAction
from app.modules.audit.models import AuditEvent
from app.modules.audit.service import MAX_METADATA_BYTES, Actor, Entity
from app.modules.firms.models import Firm
from tests.factories import make_firm, make_staff

pytestmark = pytest.mark.usefixtures("db")


def _events(firm_id: UUID) -> list[AuditEvent]:
    with tenant_session(firm_id) as db:
        return list(db.scalars(select(AuditEvent).order_by(AuditEvent.id)))


def _record(firm_id: UUID, **overrides: Any) -> None:
    values: dict[str, Any] = {
        "actor": Actor.SYSTEM,
        "action": AuditAction.FIRM_SETTINGS_UPDATED,
        "entity": Entity("firm", firm_id),
    }
    with tenant_session(firm_id) as db:
        audit.record(db, firm_id, **(values | overrides))


def test_record_inserts_every_field() -> None:
    firm_id = make_firm()
    user_id = make_staff(firm_id)
    upload_id = uuid4()

    with tenant_session(firm_id) as db:
        audit.record(
            db,
            firm_id,
            Actor.user(user_id),
            AuditAction.DOCUMENT_DOWNLOADED,
            Entity("upload", upload_id),
            metadata={"item_id": uuid4(), "at": datetime(2026, 12, 14, tzinfo=UTC), "n": 1},
            request_meta=RequestMeta(ip="2001:db8::1", user_agent="Mozilla/5.0"),
        )

    (event,) = _events(firm_id)
    assert (event.firm_id, event.actor_kind, event.actor_id) == (firm_id, "user", user_id)
    assert (event.action, event.entity_type, event.entity_id) == (
        "document.downloaded",
        "upload",
        upload_id,
    )
    assert (str(event.ip), event.user_agent) == ("2001:db8::1", "Mozilla/5.0")
    assert event.metadata_["at"] == "2026-12-14T00:00:00+00:00"
    assert isinstance(event.metadata_["item_id"], str)
    assert event.metadata_["n"] == 1
    assert event.created_at is not None


def test_record_defaults_for_system_events() -> None:
    firm_id = make_firm()

    _record(firm_id)

    (event,) = _events(firm_id)
    assert (event.actor_kind, event.actor_id, event.ip, event.user_agent) == (
        "system",
        None,
        None,
        None,
    )
    assert event.metadata_ == {}


def test_event_rolls_back_with_the_change_it_records() -> None:
    firm_id = make_firm()

    with pytest.raises(RuntimeError), tenant_session(firm_id) as db:
        db.get_one(Firm, firm_id).name = "Renamed"
        audit.record(db, firm_id, Actor.SYSTEM, AuditAction.FIRM_SETTINGS_UPDATED, Entity("firm"))
        raise RuntimeError("the change fails after auditing")

    assert _events(firm_id) == []


def test_sensitive_metadata_keys_are_redacted() -> None:
    firm_id = make_firm()

    _record(
        firm_id,
        metadata={
            "email": "ana@example.com",
            "password": "hunter2",
            "nested": {"accessToken": "abc", "items": [{"api_key": "k", "ok": 1}]},
        },
    )

    (event,) = _events(firm_id)
    assert event.metadata_ == {
        "email": "ana@example.com",
        "password": REDACTED,
        "nested": {"accessToken": REDACTED, "items": [{"api_key": REDACTED, "ok": 1}]},
    }


@pytest.mark.parametrize(
    ("metadata", "error"),
    [
        ({"blob": "x" * (MAX_METADATA_BYTES + 1)}, ValueError),
        ({"a": {"b": {"c": {"d": {"e": 1}}}}}, ValueError),
        ({"value": float("nan")}, ValueError),
        ({"value": object()}, TypeError),
        ({1: "non-string key"}, TypeError),
        ({"note": "://" * 5000}, ValueError),  # oversized string fails before the regexes
        ({"at": datetime(2026, 12, 14)}, ValueError),  # noqa: DTZ001 - naive on purpose
    ],
)
def test_invalid_metadata_is_rejected_before_insert(
    metadata: dict[str, Any], error: type[Exception]
) -> None:
    firm_id = make_firm()

    with pytest.raises(error):
        _record(firm_id, metadata=metadata)

    assert _events(firm_id) == []


def test_request_meta_is_normalised_to_fit_the_columns() -> None:
    firm_id = make_firm()

    _record(firm_id, request_meta=RequestMeta(ip="testclient", user_agent="A\x00B\n" + "x" * 600))

    (event,) = _events(firm_id)
    assert event.ip is None
    assert event.user_agent is not None
    assert len(event.user_agent) == 512
    assert event.user_agent.startswith("ABx")


def test_record_refuses_a_session_of_another_firm() -> None:
    firm_a, firm_b = make_firm(), make_firm()

    with pytest.raises(ValueError, match="tenant_session"), tenant_session(firm_a) as db:
        audit.record(db, firm_b, Actor.SYSTEM, AuditAction.FIRM_CREATED, Entity("firm"))
    with pytest.raises(ValueError, match="tenant_session"), system_session() as db:
        audit.record(db, firm_a, Actor.SYSTEM, AuditAction.FIRM_CREATED, Entity("firm"))

    assert _events(firm_a) == _events(firm_b) == []


def test_rls_rejects_an_event_for_another_firm_even_bypassing_record() -> None:
    firm_a, firm_b = make_firm(), make_firm()

    with pytest.raises(ProgrammingError, match="row-level security"), tenant_session(firm_a) as db:
        db.add(AuditEvent(firm_id=firm_b, actor_kind="system", action="x", entity_type="firm"))
        db.flush()


def test_firm_cannot_read_another_firms_events() -> None:
    firm_a, firm_b = make_firm(), make_firm()
    _record(firm_a)

    assert len(_events(firm_a)) == 1
    assert _events(firm_b) == []


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_events SET action = 'tampered'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
    ],
)
def test_app_role_cannot_rewrite_history(statement: str) -> None:
    firm_id = make_firm()
    _record(firm_id)

    with pytest.raises(DBAPIError, match="permission denied"), tenant_session(firm_id) as db:
        db.execute(text(statement))

    (event,) = _events(firm_id)
    assert event.action == "firm.settings_updated"


def test_actor_and_entity_are_validated() -> None:
    user_id = uuid4()
    with pytest.raises(ValueError, match="actor"):
        Actor("system", user_id)
    with pytest.raises(ValueError, match="actor"):
        Actor("user")
    with pytest.raises(ValueError, match="entity type"):
        Entity("Upload; DROP")
    assert Actor.user(user_id) == Actor("user", user_id)


def test_action_must_be_a_constant() -> None:
    firm_id = make_firm()

    with pytest.raises(TypeError, match="AuditAction"), tenant_session(firm_id) as session:
        audit.record(session, firm_id, Actor.SYSTEM, "firm.created", Entity("firm"))  # type: ignore[arg-type]


def test_secrets_inside_string_values_are_redacted_but_emails_kept() -> None:
    firm_id = make_firm()

    _record(
        firm_id,
        metadata={
            "url": "https://r2.example/doc.pdf?X-Amz-Signature=abc&X-Amz-Credential=k",
            "note": "invited ana@example.com, token=raw123",
        },
    )

    (event,) = _events(firm_id)
    assert event.metadata_ == {
        "url": f"https://r2.example/doc.pdf?{REDACTED}",
        "note": f"invited ana@example.com, token={REDACTED}",
    }


def test_audit_context_keys_are_kept_but_secret_keys_are_not() -> None:
    firm_id = make_firm()

    _record(
        firm_id,
        metadata={
            "mfa_method": "totp",
            "auth_method": "password_reset",
            "codes_remaining": 3,
            "session_id": "s",
            "recovery_code": "c",
            "refresh_token": "r",
            "mfa_code": "123456",
            "authCode": "a",
            "auth_key": "k",
        },
    )

    (event,) = _events(firm_id)
    assert event.metadata_ == {
        "mfa_method": "totp",
        "auth_method": "password_reset",
        "codes_remaining": 3,
        "session_id": REDACTED,
        "recovery_code": REDACTED,
        "refresh_token": REDACTED,
        "mfa_code": REDACTED,
        "authCode": REDACTED,
        "auth_key": REDACTED,
    }


def test_metadata_nesting_up_to_the_limit_is_accepted() -> None:
    firm_id = make_firm()

    _record(firm_id, metadata={"a": {"b": {"c": [1]}}})  # 4 containers incl. the top level

    (event,) = _events(firm_id)
    assert event.metadata_ == {"a": {"b": {"c": [1]}}}


def test_app_role_holds_only_select_and_insert_on_audit_events(superuser_db: Engine) -> None:
    privileges = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
    with superuser_db.connect() as connection:
        held = {
            privilege
            for privilege in privileges
            if connection.execute(
                text("SELECT has_table_privilege('clientflow_app', 'audit_events', :p)"),
                {"p": privilege},
            ).scalar_one()
        }

    assert held == {"SELECT", "INSERT"}
