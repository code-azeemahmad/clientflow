"""Staff identity: users, sessions, email tokens, MFA recovery codes (docs/database.md §3.1).

Global tables without RLS: they are read before the tenant is known. Tokens and recovery
codes are stored as SHA-256 hashes, the TOTP secret Fernet-encrypted; never raw.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    LargeBinary,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT, INET
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, check_in

VERIFY_EMAIL = "verify_email"
RESET_PASSWORD = "reset_password"  # noqa: S105 - a token purpose, not a password
INVITE = "invite"
TOKEN_PURPOSES = (VERIFY_EMAIL, RESET_PASSWORD, INVITE)
INVITE_ROLES = ("owner", "staff")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("length(full_name) <= 120", name="full_name_length"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    password_hash: Mapped[str | None]  # argon2id; NULL for demo users
    full_name: Mapped[str]
    is_demo: Mapped[bool] = mapped_column(server_default=false())
    email_verified_at: Mapped[datetime | None]
    mfa_secret_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    mfa_enabled_at: Mapped[datetime | None]
    mfa_last_totp_step: Mapped[int | None] = mapped_column(BigInteger)  # a code works once
    failed_login_count: Mapped[int] = mapped_column(server_default=text("0"))
    locked_until: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_login_at: Mapped[datetime | None]


class StaffSession(Base):
    """A signed-in staff session (the session cookie, `app.core.cookies`).

    Resolved via `resolve_session(hash)`.
    """

    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_sha256"),
        CheckConstraint("length(user_agent) <= 512", name="user_agent_length"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    mfa_verified: Mapped[bool] = mapped_column(server_default=false())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(index=True)
    revoked_at: Mapped[datetime | None]
    ip: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None]


class AuthToken(Base):
    """Single-use email token: verify email, reset password or invite (with firm and role)."""

    __tablename__ = "auth_tokens"
    __table_args__ = (
        CheckConstraint(check_in("purpose", TOKEN_PURPOSES), name="purpose"),
        CheckConstraint(check_in("role", INVITE_ROLES), name="role"),
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_sha256"),
        CheckConstraint(
            "purpose <> 'invite'"
            " OR (firm_id IS NOT NULL AND email IS NOT NULL AND role IS NOT NULL)",
            name="invite_fields",
        ),
        CheckConstraint("purpose = 'invite' OR user_id IS NOT NULL", name="user_fields"),
        CheckConstraint("purpose = 'invite' OR invited_by IS NULL", name="invited_by_invite_only"),
        # Pending invites of a firm: listing (in order), seats, replacing and cancelling.
        Index(
            "ix_auth_tokens_firm_id_created_at",
            "firm_id",
            "created_at",
            postgresql_where=text("purpose = 'invite' AND used_at IS NULL"),
        ),
        # The FK's ON DELETE SET NULL, and cancelling a removed member's invites.
        Index(
            "ix_auth_tokens_invited_by",
            "invited_by",
            postgresql_where=text("invited_by IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    purpose: Mapped[str]
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    firm_id: Mapped[UUID | None] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    email: Mapped[str | None] = mapped_column(CITEXT)
    role: Mapped[str | None]
    # Who sent an invite: listed to owners, and a removed member's invites are cancelled.
    invited_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class MfaRecoveryCode(Base):
    __tablename__ = "mfa_recovery_codes"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[bytes] = mapped_column(LargeBinary)
    used_at: Mapped[datetime | None]
