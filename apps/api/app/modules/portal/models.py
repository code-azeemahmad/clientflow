"""Client portal links and sessions (docs/database.md §3.3, docs/security.md §3). RLS by firm.

A portal link is the emailed `/p/{token}` URL; only the token's SHA-256 is stored. A request
has at most one live (unrevoked) link: rotating revokes the old one first. The client is the
request's client, so the link stores no `client_id` of its own.
A link session's link is a `(firm_id, request_id, link_id)` FK: always for its own request.

A portal session is either a client session made from a link or a staff "Open as client"
preview (`created_by_staff`, a current member), never both. Both are resolved before the
tenant is known, through `resolve_portal_token(hash)` / `resolve_portal_session(hash)`, and
refused once the client is archived. Sessions slide (2 h) within an absolute cap: 12 h for a
client session, 2 h for a preview. Previews are read-only (enforced by the upload service).
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class PortalLink(Base):
    __tablename__ = "portal_links"
    __table_args__ = (
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_sha256"),
        CheckConstraint("use_count >= 0", name="use_count_non_negative"),
        ForeignKeyConstraint(
            ["firm_id", "request_id"],
            ["document_requests.firm_id", "document_requests.id"],
            ondelete="CASCADE",
        ),
        # Target of portal_sessions' link FK: a session's link is always for its own request.
        UniqueConstraint("firm_id", "request_id", "id"),
        # One live link per request: rotating must revoke the old link first, expired or not
        # (an expired, unrevoked link still holds the slot). A partial unique index, not a
        # constraint, hence Index(unique=True). (The unique key
        # above starts with (firm_id, request_id), so it also serves the document_requests FK.)
        Index(
            "uq_portal_links_live_request",
            "firm_id",
            "request_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    request_id: Mapped[UUID]
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    last_used_at: Mapped[datetime | None]
    use_count: Mapped[int] = mapped_column(server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PortalSession(Base):
    __tablename__ = "portal_sessions"
    __table_args__ = (
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_sha256"),
        CheckConstraint("length(user_agent) <= 512", name="user_agent_length"),
        # A client session (from a link) or a staff preview, never both.
        CheckConstraint("(link_id IS NULL) <> (created_by_staff IS NULL)", name="link_xor_preview"),
        # Absolute cap despite sliding expiry: 12 h for a client session, 2 h for a preview.
        CheckConstraint(
            "expires_at <= created_at + CASE WHEN created_by_staff IS NULL"
            " THEN interval '12 hours' ELSE interval '2 hours' END",
            name="max_lifetime",
        ),
        ForeignKeyConstraint(
            ["firm_id", "request_id", "link_id"],
            ["portal_links.firm_id", "portal_links.request_id", "portal_links.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["firm_id", "request_id"],
            ["document_requests.firm_id", "document_requests.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["firm_id", "created_by_staff"],
            ["memberships.firm_id", "memberships.user_id"],
            ondelete="CASCADE",
        ),
        # Serves both the portal_links and the document_requests FK.
        Index("ix_portal_sessions_firm_id_request_id_link_id", "firm_id", "request_id", "link_id"),
        Index(
            "ix_portal_sessions_firm_id_created_by_staff",
            "firm_id",
            "created_by_staff",
            postgresql_where=text("created_by_staff IS NOT NULL"),
        ),
        # The hourly cleanup (`expired_portal_sessions`, migration 0007).
        Index("ix_portal_sessions_expires_at", "expires_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    link_id: Mapped[UUID | None]
    request_id: Mapped[UUID]
    created_by_staff: Mapped[UUID | None]  # set for "Open as client" previews: a current member
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    expires_at: Mapped[datetime]
    ip: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
