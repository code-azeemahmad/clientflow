"""Test data through the real session helpers, so RLS applies exactly as in the app.

Each factory opens its own `tenant_session`/`system_session` and returns ids (objects would
be detached). Use with the `db` fixture (rolled back after the test) or `migrated_app`
(committed: always fresh ids, never assume empty tables). Add `make_client`, `make_request`,
... with their tables (docs/testing.md §2).
"""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any
from uuid import UUID, uuid4

from app.core.db import system_session, tenant_session
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import StaffSession, User
from app.modules.firms.models import Firm, Membership

SESSION_LIFETIME = timedelta(days=7)


def new_token_hash() -> bytes:
    """A SHA-256 digest shaped like a stored token hash (32 bytes)."""
    return sha256(uuid4().bytes).digest()


def make_firm(**overrides: Any) -> UUID:
    """Sign-up flow: the firm id is chosen first, then inserted inside its own tenant session."""
    firm_id: UUID = overrides.pop("id", None) or uuid4()
    values: dict[str, Any] = {"name": "Acme Accounting", "slug": f"acme-{firm_id.hex[:12]}"}
    with tenant_session(firm_id) as db:
        db.add(Firm(id=firm_id, **(values | overrides)))
    return firm_id


def make_user(email: str | None = None, **overrides: Any) -> UUID:
    user_id = uuid4()
    values: dict[str, Any] = {
        "email": email or f"user-{user_id.hex[:12]}@example.com",
        "full_name": "Jane Doe",
    }
    with system_session() as db:
        db.add(User(id=user_id, **(values | overrides)))
    return user_id


def make_membership(firm_id: UUID, user_id: UUID, role: str = "owner", **overrides: Any) -> None:
    with tenant_session(firm_id) as db:
        db.add(Membership(firm_id=firm_id, user_id=user_id, role=role, **overrides))


def make_staff(firm_id: UUID, role: str = "owner", **user_overrides: Any) -> UUID:
    """A user who is a member of `firm_id`."""
    user_id = make_user(**user_overrides)
    make_membership(firm_id, user_id, role)
    return user_id


def make_staff_session(firm_id: UUID, user_id: UUID, **overrides: Any) -> bytes:
    """A `sessions` row; returns its token hash (what `resolve_session` takes)."""
    values: dict[str, Any] = {
        "token_hash": new_token_hash(),
        "expires_at": datetime.now(UTC) + SESSION_LIFETIME,
    }
    values |= overrides
    with system_session() as db:
        db.add(StaffSession(firm_id=firm_id, user_id=user_id, **values))
    token_hash: bytes = values["token_hash"]
    return token_hash


def make_audit_event(firm_id: UUID, action: str = "firm.created", **overrides: Any) -> None:
    values: dict[str, Any] = {"actor_kind": "system", "action": action, "entity_type": "firm"}
    with tenant_session(firm_id) as db:
        db.add(AuditEvent(firm_id=firm_id, **(values | overrides)))
