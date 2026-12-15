"""In-app notifications for staff (docs/database.md §3.3). RLS by firm.

One row per recipient: a firm-wide event is written once per member, so each person has their
own `read_at`. `(firm_id, user_id)` is an FK onto `memberships`: only a current member gets a
notification, and removing the member deletes theirs. The service must still filter by the
signed-in user (RLS isolates firms, not members).
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

# In-app paths only: one or more segments of URL-safe characters, an optional query string.
# No `.`-leading segment, `%`, `\`, whitespace or control characters, so a browser can never
# read it as another origin (`//host`, `/\host`, `/<TAB>/host`).
LINK_PATH_PATTERN = r"^(/[A-Za-z0-9_~-][A-Za-z0-9._~-]*)+/?(\?[A-Za-z0-9._~=&-]*)?$"


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint("length(kind) BETWEEN 1 AND 64", name="kind_length"),
        CheckConstraint("length(title) BETWEEN 1 AND 200", name="title_length"),
        CheckConstraint("length(link_path) <= 500", name="link_path_length"),
        CheckConstraint(f"link_path ~ '{LINK_PATH_PATTERN}'", name="link_path_in_app"),
        # Ids and short labels only, never document contents or client PII.
        CheckConstraint("octet_length(payload::text) <= 4096", name="payload_size"),
        ForeignKeyConstraint(
            ["firm_id", "user_id"],
            ["memberships.firm_id", "memberships.user_id"],
            ondelete="CASCADE",
        ),
        # A member's list and unread badge; also serves the memberships FK.
        Index(
            "ix_notifications_firm_id_user_id_read_at_created_at",
            "firm_id",
            "user_id",
            "read_at",
            text("created_at DESC"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    user_id: Mapped[UUID]
    kind: Mapped[str]
    title: Mapped[str]
    link_path: Mapped[str | None]
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    read_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
