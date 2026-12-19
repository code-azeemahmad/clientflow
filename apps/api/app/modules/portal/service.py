"""The client's view of their request (`GET /portal/request`). Never imports FastAPI."""

from collections import defaultdict
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.core.db import tenant_session
from app.core.errors import NotFoundError
from app.core.request_context import RequestMeta
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Entity
from app.modules.firms.models import Firm
from app.modules.notifications.service import notify_request
from app.modules.portal.schemas import (
    PortalFirm,
    PortalItem,
    PortalRequest,
    PortalUpload,
    PortalView,
    UploadState,
)
from app.modules.portal.sessions import (
    PortalContext,
    audit_client,
    lock_live_link,
    require_client,
)
from app.modules.requests.items import InvalidReviewError
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.requests.service import CHASING_STATUSES, load_request
from app.modules.requests.status import (
    DONE_ITEM_STATUSES,
    RequestClosedError,
    recompute_status,
)
from app.modules.uploads.models import Upload, shown_status

HIDDEN_UPLOADS = ("abandoned", "deleted")  # never finished, or removed
CLIENT_UPLOADERS = ("client", "seed")  # staff uploads are the practice's own files
CLIENT_NOTES = ("rejected", "na_proposed")  # other notes are for staff


def upload_state(upload_status: str, item_status: str) -> UploadState:
    """How an upload looks to the client, given its item's review status."""
    match upload_status:
        case "pending_upload":
            return "uploading"
        case "scanning":
            return "checking"
        case "infected" | "rejected_type":
            return "file_rejected"
        case "clean" if item_status == "accepted":
            return "accepted"
        case "clean" if item_status == "rejected":
            return "rejected_by_staff"
        case "clean":
            # TODO(T6.4): `checking` while AI validation runs, `warning` on a mismatch.
            return "looks_good"
    raise ValueError(f"upload status {upload_status} is not shown to clients")


def get_view(portal: PortalContext) -> PortalView:
    with tenant_session(portal.firm_id) as db:
        firm_name, is_demo, request = db.execute(
            select(Firm.name, Firm.is_demo, DocumentRequest)
            .join(DocumentRequest, DocumentRequest.firm_id == Firm.id)
            .where(Firm.id == portal.firm_id, DocumentRequest.id == portal.request_id)
        ).one()
        items = db.scalars(
            select(RequestItem)
            .where(
                RequestItem.firm_id == portal.firm_id,
                RequestItem.request_id == portal.request_id,
            )
            .order_by(RequestItem.position)
        ).all()
        rows = db.execute(
            select(
                Upload.id,
                Upload.item_id,
                Upload.original_filename,
                Upload.status,
                Upload.completed_at,
                Upload.link_id,
            )
            .where(
                Upload.firm_id == portal.firm_id,
                Upload.request_id == portal.request_id,
                Upload.item_id.is_not(None),
                Upload.status.not_in(HIDDEN_UPLOADS),
                Upload.uploaded_by_kind.in_(CLIENT_UPLOADERS),
            )
            .order_by(Upload.created_at, Upload.id)
        ).all()
        uploads: dict[UUID | None, list[Any]] = defaultdict(list)
        for row in rows:
            uploads[row.item_id].append(row)
        changeable = not portal.is_preview and request.status in CHASING_STATUSES
        return PortalView(
            firm=PortalFirm(name=firm_name, is_demo=is_demo),
            request=PortalRequest.model_validate(
                {"title": request.title, "due_date": request.due_date, "status": request.status}
            ),
            items=[
                PortalItem.model_validate(
                    {
                        "id": item.id,
                        "title": item.title,
                        "help_text": item.help_text,
                        "required": item.required,
                        "allow_multiple": item.allow_multiple,
                        "status": item.status,
                        "status_note": item.status_note if item.status in CLIENT_NOTES else None,
                        "uploads": [
                            PortalUpload(
                                id=upload.id,
                                filename=upload.original_filename,
                                state=upload_state(
                                    shown_status(upload.status, upload.completed_at), item.status
                                ),
                                # What `uploads.service.delete` takes: files of this link only.
                                removable=changeable
                                and upload.link_id == portal.link_id
                                and item.status not in DONE_ITEM_STATUSES
                                and not (upload.status == "pending_upload" and upload.completed_at),
                            )
                            for upload in uploads[item.id]
                        ],
                    }
                )
                for item in items
            ],
            is_preview=portal.is_preview,
        )


NA_FROM = ("missing", "rejected")  # what a client may mark "I don't have this"


def propose_not_applicable(
    portal: PortalContext, item_id: UUID, note: str, request_meta: RequestMeta
) -> PortalView:
    """The client says they don't have a document (FR-PORT-05): `na_proposed` with their note,
    for staff to confirm or undo. Leaving `missing` moves a sent request to in progress."""
    require_client(portal)
    with tenant_session(portal.firm_id) as db:
        # Lock order request -> link -> item, as staff reviews take them.
        request = load_request(db, portal.firm_id, portal.request_id, lock=True)
        if request.status not in CHASING_STATUSES:
            raise RequestClosedError
        lock_live_link(db, portal)
        item = db.execute(
            select(RequestItem)
            .where(
                RequestItem.firm_id == portal.firm_id,
                RequestItem.request_id == portal.request_id,
                RequestItem.id == item_id,
            )
            .with_for_update(key_share=True)
        ).scalar_one_or_none()
        if item is None:
            raise NotFoundError
        if item.status not in NA_FROM:
            raise InvalidReviewError
        previous = item.status
        item.status = "na_proposed"
        item.status_note = note
        db.flush()
        recompute_status(db, request)
        notify_request(
            db,
            request,
            "item_na_proposed",
            item_title=item.title,
            payload={"item_id": str(item.id)},
        )
        audit_client(
            db,
            portal,
            AuditAction.ITEM_NA_PROPOSED,
            Entity("request_item", item.id),
            request_meta,
            # Statuses only, as for staff reviews: the notes stay out of the audit log.
            metadata={"from": previous},
        )
    return get_view(portal)
