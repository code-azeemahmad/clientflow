"""Hourly upload cleanup (`uploads.expire_pending`, docs/architecture.md §8, D-36). Never
imports FastAPI; ids only in logs.

1. Uploads still `pending_upload` an hour after their presign (the file never came, or a
   `/complete` crashed after its claim) become `abandoned`; both their objects go.
2. Uploads left `scanning` because their scan was never queued (broker down) are queued again.
3. Staging objects (`*.incoming`) older than the presign reservation are deleted whatever
   their row says: a presigned PUT can land one after `/complete`, a delete or a rejection.

Each step goes on when another fails, and a firm whose update fails is skipped (logged), so
one bad firm cannot block the cleanup of the others.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy import text, update
from sqlalchemy.exc import SQLAlchemyError

from app.core.db import system_session, tenant_session
from app.integrations.storage import get_storage
from app.integrations.storage.base import StorageError, staging_key
from app.modules.uploads.models import Upload
from app.modules.uploads.service import RESERVATION_WINDOW

log = structlog.get_logger()

PENDING_LIFETIME = timedelta(hours=1)
# A scan normally starts within seconds; one queued this long ago was lost. Past a day, stop:
# a file the scanner keeps failing on stays `scanning` (never downloadable) for a person.
STUCK_SCAN_AFTER = timedelta(minutes=30)
STUCK_SCAN_GIVE_UP = timedelta(days=1)
BATCH = 500
MAX_BATCHES = 20


@dataclass(frozen=True)
class Cleanup:
    abandoned: int
    requeued: int
    staging_deleted: int


def expire_pending(now: datetime) -> Cleanup:
    return Cleanup(
        abandoned=_abandon_all(now - PENDING_LIFETIME),
        requeued=_requeue_stuck(now),
        staging_deleted=_sweep_staging(now - RESERVATION_WINDOW),
    )


def _abandon_all(before: datetime) -> int:
    total = 0
    for _ in range(MAX_BATCHES):
        found, abandoned = _abandon_batch(before)
        total += abandoned
        if found < BATCH or abandoned == 0:
            break
    return total


def _abandon_batch(before: datetime) -> tuple[int, int]:
    rows = _definer_rows(
        "SELECT firm_id, upload_id FROM stale_pending_uploads(:before, :limit)",
        {"before": before, "limit": BATCH},
    )
    abandoned = 0
    for firm_id, upload_ids in rows.items():
        try:
            with tenant_session(firm_id) as db:
                keys = db.scalars(
                    update(Upload)
                    .where(
                        Upload.firm_id == firm_id,
                        Upload.id.in_(upload_ids),
                        Upload.status == "pending_upload",  # not one completed meanwhile
                    )
                    .values(status="abandoned")
                    .returning(Upload.object_key)
                ).all()
        except SQLAlchemyError:
            log.exception("upload_abandon_failed", firm_id=str(firm_id))
            continue
        abandoned += len(keys)
        for key in keys:  # after commit: a pending upload was never counted in storage
            _delete_quietly(key)
            _delete_quietly(staging_key(key))
    return sum(len(ids) for ids in rows.values()), abandoned


def _requeue_stuck(now: datetime) -> int:
    from app.workers.tasks.uploads import enqueue_scan  # noqa: PLC0415 - tasks import services

    rows = _definer_rows(
        "SELECT firm_id, upload_id FROM stuck_scanning_uploads(:after, :before, :limit)",
        {"after": now - STUCK_SCAN_GIVE_UP, "before": now - STUCK_SCAN_AFTER, "limit": BATCH},
    )
    queued = 0
    for firm_id, upload_ids in rows.items():
        for upload_id in upload_ids:
            if not enqueue_scan(firm_id, upload_id):
                return queued  # the broker is down: the next run tries again
            queued += 1
    return queued


def _sweep_staging(before: datetime) -> int:
    try:
        return get_storage().delete_stale_staging(before)
    except StorageError as exc:
        log.error("upload_staging_sweep_failed", error=type(exc).__name__)
        return 0


def _definer_rows(query: str, params: dict[str, object]) -> dict[UUID, list[UUID]]:
    with system_session() as db:
        rows = db.execute(text(query), params).all()
    by_firm: dict[UUID, list[UUID]] = {}
    for row in rows:
        by_firm.setdefault(row.firm_id, []).append(row.upload_id)
    return by_firm


def _delete_quietly(key: str) -> None:
    try:
        get_storage().delete(key)
    except StorageError as exc:  # the request or firm purge removes the folder later
        log.warning("upload_object_delete_failed", error=type(exc).__name__)
