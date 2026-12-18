"""Upload tasks: the malware scan of each completed upload, and the hourly cleanup."""

from datetime import UTC, datetime
from uuid import UUID

import structlog
from kombu.exceptions import OperationalError
from sqlalchemy.exc import OperationalError as DatabaseUnavailableError

from app.integrations.scanner.base import ScannerError
from app.integrations.storage.base import StorageError
from app.modules.uploads import maintenance, scanning
from app.workers.celery_app import celery_app

log = structlog.get_logger()

SCAN_TASK = "uploads.scan"
SCAN_RETRIES = 5  # 30 s, 60 s, ... capped at 10 min; then the hourly job re-queues it


def enqueue_scan(firm_id: UUID, upload_id: UUID) -> bool:
    """For services, after the upload is committed as `scanning`. Ids only (never keys or
    names). False, without raising, when the broker is unreachable: the upload stays
    `scanning` and `uploads.expire_pending` queues it again."""
    try:
        celery_app.send_task(SCAN_TASK, args=(str(firm_id), str(upload_id)))
    except (OperationalError, OSError) as exc:  # text can quote the broker URL: type only
        log.error("upload_scan_enqueue_failed", upload_id=str(upload_id), error=type(exc).__name__)
        return False
    return True


@celery_app.task(  # type: ignore[untyped-decorator]  # celery has no type hints
    name=SCAN_TASK,
    autoretry_for=(ScannerError, StorageError, DatabaseUnavailableError),  # transient
    retry_backoff=30,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=SCAN_RETRIES,
    soft_time_limit=180,
    time_limit=240,
)
def scan(firm_id: str, upload_id: str) -> None:
    scanning.scan(UUID(firm_id), UUID(upload_id))


@celery_app.task(name="uploads.expire_pending", soft_time_limit=300, time_limit=360)  # type: ignore[untyped-decorator]  # celery has no type hints
def expire_pending() -> None:
    done = maintenance.expire_pending(datetime.now(UTC))
    log.info(
        "uploads_cleaned_up",
        abandoned=done.abandoned,
        requeued=done.requeued,
        staging_deleted=done.staging_deleted,
        objects_removed=done.objects_removed,
    )
