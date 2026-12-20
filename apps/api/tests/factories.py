"""Test data through the real session helpers, so RLS applies exactly as in the app.

Each factory opens its own `tenant_session`/`system_session` and returns ids (objects would
be detached). Use with the `db` fixture (rolled back after the test) or `migrated_app`
(committed: always fresh ids, never assume empty tables). Add a factory with each new
table (docs/testing.md §2).
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Any
from uuid import UUID, uuid4

from app.core.db import system_session, tenant_session
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import StaffSession, User
from app.modules.classification.models import Classification
from app.modules.clients.models import Client
from app.modules.firms.models import Firm, Membership
from app.modules.notifications.models import Notification
from app.modules.portal.models import PortalLink, PortalSession
from app.modules.requests.models import DocumentRequest, RequestItem, RequestSeries
from app.modules.templates.models import ChecklistTemplate, TemplateItem
from app.modules.uploads.models import Upload, object_key

SESSION_LIFETIME = timedelta(days=7)
PORTAL_LINK_LIFETIME = timedelta(days=30)  # arbitrary, just live (the rule is due date + 14 days)
# Under the 2 h preview cap even though `created_at` (now()) is the test transaction start.
PORTAL_SESSION_LIFETIME = timedelta(hours=1)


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


def make_client(firm_id: UUID, **overrides: Any) -> UUID:
    client_id: UUID = overrides.pop("id", None) or uuid4()
    values: dict[str, Any] = {
        "display_name": "Sam Client",
        "email": f"client-{client_id.hex[:12]}@example.com",
    }
    with tenant_session(firm_id) as db:
        db.add(Client(id=client_id, firm_id=firm_id, **(values | overrides)))
    return client_id


def make_template(firm_id: UUID, **overrides: Any) -> UUID:
    template_id: UUID = overrides.pop("id", None) or uuid4()
    values: dict[str, Any] = {"name": f"Template {template_id.hex[:8]}"}
    with tenant_session(firm_id) as db:
        db.add(ChecklistTemplate(id=template_id, firm_id=firm_id, **(values | overrides)))
    return template_id


def make_template_item(
    firm_id: UUID, template_id: UUID, position: int = 0, **overrides: Any
) -> UUID:
    item_id: UUID = overrides.pop("id", None) or uuid4()
    values: dict[str, Any] = {"title": "Bank statements"}
    with tenant_session(firm_id) as db:
        db.add(
            TemplateItem(
                id=item_id,
                firm_id=firm_id,
                template_id=template_id,
                position=position,
                **(values | overrides),
            )
        )
    return item_id


def make_series(firm_id: UUID, client_id: UUID, **overrides: Any) -> UUID:
    series_id: UUID = overrides.pop("id", None) or uuid4()
    values: dict[str, Any] = {
        "recurrence": "quarterly",
        "anchor_date": date(2026, 1, 1),
        "next_period_start": date(2026, 4, 1),
    }
    with tenant_session(firm_id) as db:
        db.add(
            RequestSeries(
                id=series_id, firm_id=firm_id, client_id=client_id, **(values | overrides)
            )
        )
    return series_id


def make_request(firm_id: UUID, client_id: UUID, created_by: UUID, **overrides: Any) -> UUID:
    """A draft document request. `created_by` must be a user (global table, plain FK)."""
    request_id: UUID = overrides.pop("id", None) or uuid4()
    values: dict[str, Any] = {"title": "Q1 bookkeeping", "due_date": date(2026, 4, 14)}
    with tenant_session(firm_id) as db:
        db.add(
            DocumentRequest(
                id=request_id,
                firm_id=firm_id,
                client_id=client_id,
                created_by=created_by,
                **(values | overrides),
            )
        )
    return request_id


def make_request_item(firm_id: UUID, request_id: UUID, position: int = 0, **overrides: Any) -> UUID:
    item_id: UUID = overrides.pop("id", None) or uuid4()
    values: dict[str, Any] = {"title": "Bank statements"}
    with tenant_session(firm_id) as db:
        db.add(
            RequestItem(
                id=item_id,
                firm_id=firm_id,
                request_id=request_id,
                position=position,
                **(values | overrides),
            )
        )
    return item_id


def make_notification(firm_id: UUID, user_id: UUID, **overrides: Any) -> UUID:
    """`user_id` must be a member of `firm_id` (FK onto memberships)."""
    notification_id: UUID = overrides.pop("id", None) or uuid4()
    values: dict[str, Any] = {"kind": "upload.received", "title": "New upload"}
    with tenant_session(firm_id) as db:
        db.add(
            Notification(
                id=notification_id, firm_id=firm_id, user_id=user_id, **(values | overrides)
            )
        )
    return notification_id


def make_portal_link(firm_id: UUID, request_id: UUID, **overrides: Any) -> UUID:
    """A live portal link for the request."""
    link_id: UUID = overrides.pop("id", None) or uuid4()
    values: dict[str, Any] = {
        "token_hash": new_token_hash(),
        "expires_at": datetime.now(UTC) + PORTAL_LINK_LIFETIME,
    }
    with tenant_session(firm_id) as db:
        db.add(
            PortalLink(id=link_id, firm_id=firm_id, request_id=request_id, **(values | overrides))
        )
    return link_id


def make_portal_session(
    firm_id: UUID,
    request_id: UUID,
    *,
    link_id: UUID | None = None,
    created_by_staff: UUID | None = None,
    **overrides: Any,
) -> bytes:
    """A portal session; returns its token hash. Pass `link_id` for a client session or
    `created_by_staff` (a member of the firm) for a staff preview."""
    token_hash: bytes = overrides.pop("token_hash", None) or new_token_hash()
    values: dict[str, Any] = {"expires_at": datetime.now(UTC) + PORTAL_SESSION_LIFETIME}
    with tenant_session(firm_id) as db:
        db.add(
            PortalSession(
                firm_id=firm_id,
                request_id=request_id,
                link_id=link_id,
                created_by_staff=created_by_staff,
                token_hash=token_hash,
                **(values | overrides),
            )
        )
    return token_hash


def make_upload(
    firm_id: UUID, request_id: UUID, item_id: UUID | None = None, **overrides: Any
) -> UUID:
    """A client upload waiting for its PUT, with the only object key the row accepts."""
    upload_id: UUID = overrides.pop("id", None) or uuid4()
    values: dict[str, Any] = {
        "uploaded_by_kind": "client",
        "object_key": object_key(firm_id, request_id, upload_id),
        "original_filename": "statement.pdf",
        "declared_content_type": "application/pdf",
        "size_bytes": 1024,
    }
    with tenant_session(firm_id) as db:
        db.add(
            Upload(
                id=upload_id,
                firm_id=firm_id,
                request_id=request_id,
                item_id=item_id,
                **(values | overrides),
            )
        )
    return upload_id


def make_classification(firm_id: UUID, upload_id: UUID, **overrides: Any) -> UUID:
    """An AI check that found the document it expected."""
    classification_id: UUID = overrides.pop("id", None) or uuid4()
    values: dict[str, Any] = {
        "provider": "fake",
        "model": "fake-1",
        "prompt_version": "v1",
        "expected_doc_type": "bank_statement",
        "doc_type": "bank_statement",
        "is_legible": True,
        "confidence": Decimal("0.95"),
        "decision": "verified",
    }
    with tenant_session(firm_id) as db:
        db.add(
            Classification(
                id=classification_id,
                firm_id=firm_id,
                upload_id=upload_id,
                **(values | overrides),
            )
        )
    return classification_id
