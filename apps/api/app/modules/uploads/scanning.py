"""The malware scan of a completed upload (docs/architecture.md §7 step 4, security.md §5).
Never imports FastAPI. Run by the `uploads.scan` task; safe to run twice.

1. Read the upload: only a `scanning` row is scanned (anything else was decided already).
2. Stream the final object (never a staging one) to the scanner, keeping a spooled copy.
3. Infected, or not the type its bytes say it is → mark the row (`infected` /
   `rejected_type`), take its size off the firm's storage, then delete the object.
   Clean → `clean` with the detected type and PDF page count; a still-open item becomes
   `received` (also one the client had proposed as not applicable: a file came after all).
4. After the commit, queue the AI check of a clean file if the firm has it on (P6).

The verdict is recorded before the object goes, so a crash cannot lose it; a failed delete
fails the task, and its retry finds the row already decided and deletes the object again. A
row marked infected or rejected is never downloadable meanwhile. Ids only in logs, never keys
or names.
"""

import tempfile
from collections.abc import Iterable, Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import IO, Literal
from uuid import UUID

import filetype
import structlog
from pypdf import PdfReader
from pypdf.generic import DictionaryObject
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.db import tenant_session
from app.core.errors import RateLimitedError
from app.core.plans import AI_CHECKS_PER_FIRM_DAILY_RATE, AI_CHECKS_PER_FIRM_HOURLY_RATE
from app.core.ratelimit import Check, enforce_all, identity, parse_rate
from app.integrations.scanner import get_scanner
from app.integrations.storage import get_storage
from app.integrations.storage.base import ObjectNotFoundError, StorageError
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.firms.models import Firm
from app.modules.notifications.service import notify_request
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.requests.service import CHASING_STATUSES
from app.modules.requests.status import recompute_status
from app.modules.uploads.models import Upload

log = structlog.get_logger()

SPOOL_IN_MEMORY_BYTES = 1024 * 1024  # larger files spill to a temporary file
MAGIC_BYTES = 261  # what `filetype` needs to recognise every supported type
RECEIVABLE_ITEMS = ("missing", "rejected", "na_proposed")  # a clean file moves these on

REJECTED_UPLOADS = ("infected", "rejected_type")  # their object must not stay

Outcome = Literal["clean", "infected", "rejected_type", "skipped"]


@dataclass(frozen=True)
class _Target:
    final_key: str
    request_id: UUID
    item_id: UUID | None
    size: int
    declared_type: str


MAX_PAGE_COUNT = 10_000  # a larger declared count is not believed


@dataclass(frozen=True)
class _Findings:
    status: Literal["clean", "infected", "rejected_type"]
    scan_result: str
    detected_type: str | None = None
    page_count: int | None = None


def scan(firm_id: UUID, upload_id: UUID) -> Outcome:
    found = _load(firm_id, upload_id)
    if found is None:
        return "skipped"
    status, target = found
    if status in REJECTED_UPLOADS:  # a retry after a failed delete: finish it
        get_storage().delete(target.final_key)
        return "skipped"
    if status != "scanning":
        return "skipped"
    try:
        findings = _inspect(target)
    except ObjectNotFoundError:  # its request or firm was purged meanwhile
        findings = _Findings("rejected_type", "missing")
    if findings.status == "clean":
        if _mark_clean(firm_id, upload_id, target, findings):
            enqueue_check(firm_id, upload_id)
    elif _mark_rejected(firm_id, upload_id, target, findings):
        get_storage().delete(target.final_key)  # raises on failure: the retry deletes it
    log.info("upload_scanned", upload_id=str(upload_id), outcome=findings.status)
    return findings.status


def _load(firm_id: UUID, upload_id: UUID) -> tuple[str, _Target] | None:
    with tenant_session(firm_id) as db:
        upload = db.execute(
            select(Upload).where(Upload.firm_id == firm_id, Upload.id == upload_id)
        ).scalar_one_or_none()
        if upload is None:
            return None
        return upload.status, _Target(
            upload.object_key,
            upload.request_id,
            upload.item_id,
            upload.size_bytes,
            upload.declared_content_type,
        )


# --- what the bytes say ---------------------------------------------------------------------


def _inspect(target: _Target) -> _Findings:
    with (
        closing(get_storage().stream(target.final_key)) as chunks,
        tempfile.SpooledTemporaryFile(max_size=SPOOL_IN_MEMORY_BYTES) as copy,
    ):
        verdict = get_scanner().scan(_kept(chunks, copy))
        if verdict.infected:
            return _Findings("infected", f"FOUND {verdict.signature}")
        if copy.tell() != target.size:  # a short read: retry rather than destroy the file
            raise StorageError("object read short")
        copy.seek(0)
        detected = filetype.guess_mime(copy.read(MAGIC_BYTES))
        if detected != target.declared_type:  # also covers an unknown type (None)
            return _Findings("rejected_type", "type_mismatch", detected)
        copy.seek(0)
        pages = _page_count(copy) if detected == "application/pdf" else None
        return _Findings("clean", "OK", detected, pages)


def _kept(chunks: Iterable[bytes], copy: IO[bytes]) -> Iterator[bytes]:
    """The chunks as they go to the scanner, also written to `copy`."""
    for chunk in chunks:
        copy.write(chunk)
        yield chunk


def _page_count(pdf: IO[bytes]) -> int | None:
    """None when the PDF is encrypted or pypdf cannot read it: the file still goes to staff,
    and the AI pre-checks (P6, ai-validation.md) report it as unreadable.

    Reads the page tree's declared /Count instead of `len(reader.pages)`, which walks and
    flattens the whole tree: a hostile PDF could make that cost the worker minutes or GBs.
    The count is display metadata only."""
    try:
        reader = PdfReader(pdf)
        if reader.is_encrypted:
            return None
        pages = reader.root_object["/Pages"]  # [] resolves indirect objects; .get() does not
        count = pages["/Count"] if isinstance(pages, DictionaryObject) else None
        return count if isinstance(count, int) and 0 <= count <= MAX_PAGE_COUNT else None
    except Exception as exc:  # pypdf raises many types on a malformed file
        log.warning("upload_pdf_unreadable", error=type(exc).__name__)
        return None


# --- the decision -----------------------------------------------------------------------------


def _mark_clean(firm_id: UUID, upload_id: UUID, target: _Target, findings: _Findings) -> bool:
    """Whether the file now needs an AI check. Lock order document_requests -> request_items ->
    uploads, as staff item reviews."""
    with tenant_session(firm_id) as db:
        request = db.execute(
            select(DocumentRequest)
            .where(DocumentRequest.firm_id == firm_id, DocumentRequest.id == target.request_id)
            .with_for_update(key_share=True)
        ).scalar_one_or_none()
        if request is None:  # purged meanwhile: the upload went with it
            return False
        item = _locked_item(db, firm_id, target)
        if not _claim_scanning(db, firm_id, upload_id, findings):
            return False  # deleted meanwhile
        receivable = request.status in CHASING_STATUSES
        if item is not None and item.status in RECEIVABLE_ITEMS and receivable:
            if item.status != "rejected":
                item.status_note = None  # the client's "I don't have this"
            # A rejection's note stays until the next review: `reopen_if_unanswered` needs it.
            item.status = "received"
            db.flush()
            recompute_status(db, request)
        if receivable:  # a closed or cancelled request's people are not chased about it
            notify_request(
                db,
                request,
                "upload_received",
                item_title=item.title if item is not None else None,
                payload={"upload_id": str(upload_id)},
            )
        _audit(db, firm_id, upload_id, findings)
        return ai_checks_on(db, firm_id)


def ai_checks_on(db: Session, firm_id: UUID) -> bool:
    return db.execute(select(Firm.ai_enabled).where(Firm.id == firm_id)).scalar_one()


def enqueue_check(firm_id: UUID, upload_id: UUID) -> None:
    """After the commit. With the broker down or the firm over its AI limit, staff review the
    file without a check."""
    from app.workers.tasks.classification import (  # noqa: PLC0415 - tasks import services
        enqueue_validation,
    )

    firm = identity(str(firm_id))
    limits = [
        Check("ai.firm_hourly", parse_rate(AI_CHECKS_PER_FIRM_HOURLY_RATE), firm),
        Check("ai.firm_daily", parse_rate(AI_CHECKS_PER_FIRM_DAILY_RATE), firm),
    ]
    try:
        enforce_all(limits, fail_open=True)  # Valkey is the broker too: queueing then fails
    except RateLimitedError:
        log.warning("ai_check_skipped_over_limit", firm_id=str(firm_id), upload_id=str(upload_id))
        return
    enqueue_validation(firm_id, upload_id)


def _mark_rejected(firm_id: UUID, upload_id: UUID, target: _Target, findings: _Findings) -> bool:
    """Lock order firms -> uploads; its size comes off the counter (COUNTED_UPLOADS). False
    when the upload is no longer `scanning` (the client's delete freed its size and object)."""
    with tenant_session(firm_id) as db:
        db.execute(select(Firm.id).where(Firm.id == firm_id).with_for_update(key_share=True))
        if not _claim_scanning(db, firm_id, upload_id, findings):
            return False
        db.execute(
            update(Firm)
            .where(Firm.id == firm_id)
            .values(storage_bytes_used=Firm.storage_bytes_used - target.size)
        )
        if findings.status == "infected":  # on closed requests too: staff should know
            _notify_infected(db, firm_id, upload_id, target)
        _audit(db, firm_id, upload_id, findings)
    return True


def _notify_infected(db: Session, firm_id: UUID, upload_id: UUID, target: _Target) -> None:
    """Unlocked reads: the firm row lock already orders this against the client's delete."""
    request = db.execute(
        select(DocumentRequest).where(
            DocumentRequest.firm_id == firm_id, DocumentRequest.id == target.request_id
        )
    ).scalar_one_or_none()
    if request is None:  # purged meanwhile
        return
    item_title = (
        db.execute(
            select(RequestItem.title).where(
                RequestItem.firm_id == firm_id, RequestItem.id == target.item_id
            )
        ).scalar_one_or_none()
        if target.item_id is not None
        else None
    )
    notify_request(
        db, request, "upload_infected", item_title=item_title, payload={"upload_id": str(upload_id)}
    )


def _locked_item(db: Session, firm_id: UUID, target: _Target) -> RequestItem | None:
    if target.item_id is None:
        return None
    return db.execute(
        select(RequestItem)
        .where(RequestItem.firm_id == firm_id, RequestItem.id == target.item_id)
        .with_for_update(key_share=True)
    ).scalar_one_or_none()


def _claim_scanning(db: Session, firm_id: UUID, upload_id: UUID, findings: _Findings) -> bool:
    """Record the findings if the upload is still `scanning` (not deleted meanwhile)."""
    changed = db.execute(
        update(Upload)
        .where(Upload.firm_id == firm_id, Upload.id == upload_id, Upload.status == "scanning")
        .values(
            status=findings.status,
            scan_result=findings.scan_result,
            detected_content_type=findings.detected_type,
            page_count=findings.page_count,
            scanned_at=datetime.now(UTC),
        )
        .returning(Upload.id)
    ).scalar_one_or_none()
    return changed is not None


def _audit(db: Session, firm_id: UUID, upload_id: UUID, findings: _Findings) -> None:
    record(
        db,
        firm_id,
        Actor.SYSTEM,
        AuditAction.UPLOAD_SCANNED,
        Entity("upload", upload_id),
        metadata={"result": findings.status},
    )
