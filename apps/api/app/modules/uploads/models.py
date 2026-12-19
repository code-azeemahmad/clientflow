"""Uploaded files (docs/database.md §3.3, docs/security.md §6). RLS by firm.

The object key is server-generated and a CHECK ties it to the row's own ids
(`firms/{firm_id}/req/{request_id}/{id}`), so a row can never point at another firm's or
another request's object. The browser PUTs to `{object_key}.incoming`; `/complete` copies the
checked version to `object_key` (D-36), so no presigned URL ever writes the final key.

The item is a `(firm_id, request_id, item_id)` FK: it always belongs to the upload's own
request; deleting the item keeps the upload with `item_id` NULL.
A client upload records the portal link it came through (same 3-column pattern), so a session
can only act on its own link's uploads; staff and seed uploads have no link.
Only `clean` uploads are downloadable (T4.7); `pending_upload` rows older than 1 h are found
through `stale_pending_uploads()` and marked `abandoned`.
"""

from datetime import UTC, datetime, timedelta
from typing import Literal, get_args
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, check_in

UploadStatus = Literal[
    "pending_upload", "scanning", "clean", "infected", "rejected_type", "abandoned", "deleted"
]
UploaderKind = Literal["client", "staff", "seed"]
UPLOAD_STATUSES = get_args(UploadStatus)
UPLOADER_KINDS = get_args(UploaderKind)
# Their objects must not stay in storage (`object_deleted_at`, migration 0009).
REMOVED_UPLOADS = ("infected", "rejected_type", "abandoned", "deleted")
_REMOVED_SQL = "status IN ('infected', 'rejected_type', 'abandoned', 'deleted')"
ALLOWED_CONTENT_TYPES = ("application/pdf", "image/jpeg", "image/png")
# Plan limit, also a CHECK (migration 0006): raising it needs a migration. Demo firms are capped
# lower in code.
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
_OBJECT_KEY_SQL = "'firms/' || firm_id::text || '/req/' || request_id::text || '/' || id::text"

_CONTENT_TYPES_SQL = ", ".join(f"'{value}'" for value in ALLOWED_CONTENT_TYPES)


def object_key(firm_id: UUID, request_id: UUID, upload_id: UUID) -> str:
    """The only key an upload row accepts: must stay in step with `_OBJECT_KEY_SQL` (the CHECK
    ck_uploads_object_key_matches_ids)."""
    return f"firms/{firm_id}/req/{request_id}/{upload_id}"


# `/complete` takes seconds; a claim older than this was left by a crash (the hourly cleanup
# abandons it).
COMPLETING_FOR = timedelta(minutes=5)


def is_completing(status: str, completed_at: datetime | None) -> bool:
    """`/complete` is checking the file right now."""
    return (
        status == "pending_upload"
        and completed_at is not None
        and datetime.now(UTC) - completed_at < COMPLETING_FOR
    )


def shown_status(status: str, completed_at: datetime | None) -> str:
    """The status people see: a file being completed is still stored as `pending_upload`, but
    it has arrived, so it shows as `scanning`."""
    return "scanning" if is_completing(status, completed_at) else status


class Upload(Base):
    __tablename__ = "uploads"
    __table_args__ = (
        CheckConstraint(check_in("status", UPLOAD_STATUSES), name="status"),
        CheckConstraint(check_in("uploaded_by_kind", UPLOADER_KINDS), name="uploaded_by_kind"),
        CheckConstraint(
            f"declared_content_type IN ({_CONTENT_TYPES_SQL})", name="declared_content_type"
        ),
        CheckConstraint(f"object_key = {_OBJECT_KEY_SQL}", name="object_key_matches_ids"),
        CheckConstraint(f"size_bytes BETWEEN 1 AND {MAX_UPLOAD_BYTES}", name="size_bytes_range"),
        CheckConstraint(
            "(uploaded_by_kind = 'staff') = (uploaded_by_user IS NOT NULL)",
            name="staff_uploader",
        ),
        CheckConstraint("status <> 'deleted' OR deleted_at IS NOT NULL", name="deleted_at_set"),
        CheckConstraint(
            "length(original_filename) BETWEEN 1 AND 255", name="original_filename_length"
        ),
        CheckConstraint(
            "length(detected_content_type) <= 100", name="detected_content_type_length"
        ),
        CheckConstraint("length(scan_result) <= 500", name="scan_result_length"),
        CheckConstraint("page_count >= 0", name="page_count_non_negative"),
        # One-way on purpose: the link FK's SET NULL must never violate it.
        CheckConstraint("uploaded_by_kind = 'client' OR link_id IS NULL", name="link_client_only"),
        CheckConstraint(
            f"object_deleted_at IS NULL OR {_REMOVED_SQL}",
            name="object_deleted_only_when_removed",
        ),
        ForeignKeyConstraint(
            ["firm_id", "request_id"],
            ["document_requests.firm_id", "document_requests.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["firm_id", "request_id", "item_id"],
            ["request_items.firm_id", "request_items.request_id", "request_items.id"],
            ondelete="SET NULL (item_id)",
        ),
        ForeignKeyConstraint(
            ["firm_id", "request_id", "link_id"],
            ["portal_links.firm_id", "portal_links.request_id", "portal_links.id"],
            ondelete="SET NULL (link_id)",
        ),
        UniqueConstraint("firm_id", "id"),  # target of composite tenant FKs (D-31)
        Index("ix_uploads_firm_id_request_id_created_at", "firm_id", "request_id", "created_at"),
        Index(
            "ix_uploads_firm_id_request_id_item_id",
            "firm_id",
            "request_id",
            "item_id",
            postgresql_where=text("item_id IS NOT NULL"),
        ),
        Index(
            "ix_uploads_firm_id_request_id_link_id",
            "firm_id",
            "request_id",
            "link_id",
            postgresql_where=text("link_id IS NOT NULL"),
        ),
        Index(
            "ix_uploads_status_created_at",
            "status",
            "created_at",
            postgresql_where=text("status IN ('pending_upload', 'scanning')"),
        ),
        Index(
            "ix_uploads_object_cleanup",
            "created_at",
            "id",
            postgresql_where=text(f"object_deleted_at IS NULL AND {_REMOVED_SQL}"),
        ),
        Index(
            "ix_uploads_uploaded_by_user",
            "uploaded_by_user",
            postgresql_where=text("uploaded_by_user IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    request_id: Mapped[UUID]
    item_id: Mapped[UUID | None]
    uploaded_by_kind: Mapped[str]
    uploaded_by_user: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))  # history
    link_id: Mapped[UUID | None]  # the portal link a client upload came through
    object_key: Mapped[str]
    original_filename: Mapped[str]  # metadata only, never used in a path
    declared_content_type: Mapped[str]
    detected_content_type: Mapped[str | None]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    page_count: Mapped[int | None] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(server_default="pending_upload")
    scan_result: Mapped[str | None]
    scanned_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    completed_at: Mapped[datetime | None]
    deleted_at: Mapped[datetime | None]
    object_deleted_at: Mapped[datetime | None]  # its objects are confirmed gone from storage
