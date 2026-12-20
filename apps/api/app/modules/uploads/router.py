"""Staff routes for a request's files. HTTP only: the rules live in `uploads/staff.py`."""

from http import HTTPStatus
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.core.deps import firm_write_limit, request_meta
from app.core.errors import Problem
from app.core.plans import DOWNLOAD_RATE, ITEM_WRITE_RATE
from app.modules.auth.sessions import StaffContext
from app.modules.classification.schemas import RevalidateAccepted
from app.modules.requests.schemas import RequestDetail
from app.modules.uploads import staff as staff_uploads
from app.modules.uploads.schemas import DownloadUrlOut, UploadMove

_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNAUTHORIZED.value: {"model": Problem, "description": "Not signed in"},
    HTTPStatus.FORBIDDEN.value: {"model": Problem, "description": "Not allowed or CSRF failed"},
    HTTPStatus.NOT_FOUND.value: {"model": Problem, "description": "No such file or item"},
    HTTPStatus.CONFLICT.value: {"model": Problem, "description": "Conflicts with current state"},
}


def _no_store(response: Response) -> None:
    """Download URLs and request details must never sit in a cache."""
    response.headers["Cache-Control"] = "no-store"


uploads_router = APIRouter(
    prefix="/uploads", tags=["uploads"], responses=_ERRORS, dependencies=[Depends(_no_store)]
)

# Moves and deletes change items: they share the per-firm item write rate. Each download
# or preview writes an audit row, so downloads have their own per-firm cap.
ItemWriter = Annotated[StaffContext, Depends(firm_write_limit("items.write", ITEM_WRITE_RATE))]
Downloader = Annotated[StaffContext, Depends(firm_write_limit("uploads.download", DOWNLOAD_RATE))]


@uploads_router.get("/{upload_id}/download-url")
def get_download_url(upload_id: UUID, request: Request, staff: Downloader) -> DownloadUrlOut:
    """A 60-second attachment URL for a clean file (audited); `409 upload_not_clean`."""
    found = staff_uploads.download_url(staff, upload_id, request_meta(request))
    return DownloadUrlOut(url=found.url, expires_at=found.expires_at)


@uploads_router.get("/{upload_id}/preview-url")
def get_preview_url(upload_id: UUID, request: Request, staff: Downloader) -> DownloadUrlOut:
    """A 60-second URL that shows a clean file in the browser (audited, counted with the
    downloads); `409 upload_not_clean`."""
    found = staff_uploads.preview_url(staff, upload_id, request_meta(request))
    return DownloadUrlOut(url=found.url, expires_at=found.expires_at)


@uploads_router.patch("/{upload_id}")
def move_upload(
    upload_id: UUID, body: UploadMove, request: Request, staff: ItemWriter
) -> RequestDetail:
    """Move a clean file to another item of its request; the target item is received and the
    old one goes back to missing if no clean file is left. `409 item_closed` for an accepted
    item, `upload_not_clean`, `item_has_upload`, `item_upload_limit`, `request_closed`."""
    return staff_uploads.move(staff, upload_id, body.item_id, request_meta(request))


@uploads_router.post("/{upload_id}/revalidate", status_code=HTTPStatus.ACCEPTED)
def revalidate_upload(upload_id: UUID, staff: ItemWriter) -> RevalidateAccepted:
    """Queue a new AI check of a clean file; the result appears on the request when it is done.
    `409 upload_not_clean`, `request_closed`, `ai_checks_off`, `demo_ai_limit`; `429` over the
    firm's hourly or daily checks, or within a minute of asking for the same file;
    `503` when it could not be queued."""
    staff_uploads.revalidate(staff, upload_id)
    return RevalidateAccepted(upload_id=upload_id)


@uploads_router.delete("/{upload_id}", status_code=HTTPStatus.NO_CONTENT)
def delete_request_upload(upload_id: UUID, request: Request, staff: ItemWriter) -> Response:
    """Delete a file (audited); its item goes back to missing if no clean file is left.
    `409 item_closed` for an accepted item, `upload_completing`, `request_closed`."""
    staff_uploads.delete(staff, upload_id, request_meta(request))
    # A returned Response does not get the headers the `_no_store` dependency set.
    return Response(status_code=HTTPStatus.NO_CONTENT, headers={"Cache-Control": "no-store"})
