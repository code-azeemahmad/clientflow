"""Append-only audit trail (FR-AUD-01, docs/security.md §2).

Call `record(...)` inside the same `tenant_session(firm_id)` as the change it describes, so the
event commits or rolls back with it. The app role can only INSERT and SELECT `audit_events`
(UPDATE/DELETE revoked in migration 0001), and RLS rejects events for another firm.

Metadata is for context (ids, field names, old/new plan), never secrets or document contents.
As a safety net:
- values under keys that look secret (`password`, `token`, `session`, `recovery`, ... as in
  `app.core.logging`, except `mfa`/`auth`, which name audit context) are stored as `[redacted]`;
  so name counters and ids accordingly (`codes_remaining`, not `recovery_codes_remaining`);
- string values lose URL query strings, DSN passwords, bearer tokens and `secret=value` pairs
  (emails are kept: the owner must see who was invited or removed);
- keys must be strings, datetimes timezone-aware, nesting at most `MAX_METADATA_DEPTH` objects or
  arrays (the top-level object counts), and the JSON at most `MAX_METADATA_BYTES`.
Invalid metadata raises (ValueError/TypeError), which rolls back the change being recorded:
this is a programming error, not a client error.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, ClassVar, Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.db import session_firm_id
from app.core.logging import REDACTED, is_sensitive_key, redact_secrets_in_text
from app.core.request_context import RequestMeta
from app.modules.audit.actions import AuditAction
from app.modules.audit.models import AuditEvent

MAX_METADATA_BYTES = 4096
MAX_METADATA_DEPTH = 4
# Segments `is_sensitive_key` treats as secret in logs but that are normal audit context.
_AUDIT_CONTEXT_SEGMENTS = frozenset({"mfa", "auth"})
# ...but these words after them still name a secret (`mfa_code`, `auth_key`).
_SECRET_AFTER_CONTEXT = re.compile(r"(?:mfa|auth)[_\-.\s]*(?:code|key|secret)", re.IGNORECASE)
_ENTITY_TYPE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")

ActorKind = Literal["user", "client", "system"]


@dataclass(frozen=True)
class Actor:
    """Who did it: a staff user, a portal client, or the system (tasks, webhooks)."""

    kind: ActorKind
    id: UUID | None = None

    SYSTEM: ClassVar[Actor]

    def __post_init__(self) -> None:
        if (self.kind == "system") != (self.id is None):
            raise ValueError("system actors have no id; user and client actors need one")

    @classmethod
    def user(cls, user_id: UUID) -> Actor:
        return cls("user", user_id)

    @classmethod
    def client(cls, client_id: UUID) -> Actor:
        return cls("client", client_id)


Actor.SYSTEM = Actor("system")


@dataclass(frozen=True)
class Entity:
    """What it was done to, e.g. `Entity("upload", upload_id)`; `id` may be None (firm-wide)."""

    type: str
    id: UUID | None = None

    def __post_init__(self) -> None:
        if _ENTITY_TYPE.fullmatch(self.type) is None:
            raise ValueError(f"Invalid audit entity type {self.type!r}")


def _is_secret_key(key: object) -> bool:
    if not isinstance(key, str):
        raise TypeError("Audit metadata keys must be strings")
    if _SECRET_AFTER_CONTEXT.search(key):
        return True
    return is_sensitive_key(key, ignore=_AUDIT_CONTEXT_SEGMENTS)


def _redact(value: Any, depth: int) -> Any:
    """Copy with secrets redacted. `depth` = objects/arrays enclosing `value`, top level = 1."""
    if isinstance(value, Mapping | list | tuple) and depth > MAX_METADATA_DEPTH:
        raise ValueError("Audit metadata is nested too deeply")
    if isinstance(value, Mapping):
        return {
            key: REDACTED if _is_secret_key(key) else _redact(item, depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [_redact(item, depth + 1) for item in value]
    if isinstance(value, str):
        # Fail before running the redaction regexes over an oversized value.
        if len(value) > MAX_METADATA_BYTES:
            raise ValueError(f"Audit metadata exceeds {MAX_METADATA_BYTES} bytes")
        return redact_secrets_in_text(value)
    return value


def _encode(value: object) -> str:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("Audit metadata datetimes must be timezone-aware")
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"Audit metadata value of type {type(value).__name__} is not JSON")


def _clean_metadata(metadata: Mapping[str, Any] | None) -> dict[str, Any]:
    """Redacted, JSON-normalised copy of `metadata`; raises if it is not JSON or too large."""
    if not metadata:
        return {}
    payload = json.dumps(
        _redact(metadata, depth=1), default=_encode, ensure_ascii=False, allow_nan=False
    )
    if len(payload.encode()) > MAX_METADATA_BYTES:
        raise ValueError(f"Audit metadata exceeds {MAX_METADATA_BYTES} bytes")
    cleaned: dict[str, Any] = json.loads(payload)
    return cleaned


def record(  # noqa: PLR0913 - signature fixed by implementation-plan T1.8
    db: Session,
    firm_id: UUID,
    actor: Actor,
    action: AuditAction,
    entity: Entity,
    *,
    metadata: Mapping[str, Any] | None = None,
    request_meta: RequestMeta | None = None,
) -> None:
    """Add one audit event to `db`'s transaction (flushed now, so errors surface here).

    `db` must be a `tenant_session(firm_id)` for the same firm: the event commits or rolls
    back with the change it records.
    """
    if session_firm_id(db) != firm_id:
        raise ValueError("record() needs the tenant_session of the firm being audited")
    if not isinstance(action, AuditAction):
        raise TypeError("action must be an AuditAction")
    meta = request_meta or RequestMeta()
    db.add(
        AuditEvent(
            firm_id=firm_id,
            actor_kind=actor.kind,
            actor_id=actor.id,
            action=action.value,
            entity_type=entity.type,
            entity_id=entity.id,
            ip=meta.ip,
            user_agent=meta.user_agent,
            metadata_=_clean_metadata(metadata),
        )
    )
    db.flush()
