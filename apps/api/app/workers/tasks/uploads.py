"""Upload tasks. The scan itself (`uploads.scan`) arrives with the scanner in T4.6."""

from uuid import UUID

import structlog
from kombu.exceptions import OperationalError

from app.workers.celery_app import celery_app

log = structlog.get_logger()

SCAN_TASK = "uploads.scan"


def enqueue_scan(firm_id: UUID, upload_id: UUID) -> bool:
    """For services, after the upload is committed as `scanning`. Ids only (never keys or
    names). False, without raising, when the broker is unreachable: the upload stays
    `scanning` and the expire job re-enqueues stuck scans (T4.6)."""
    try:
        celery_app.send_task(SCAN_TASK, args=(str(firm_id), str(upload_id)))
    except (OperationalError, OSError) as exc:  # text can quote the broker URL: type only
        # TODO(T4.6): expire_pending re-enqueues uploads left in `scanning`.
        log.error("upload_scan_enqueue_failed", upload_id=str(upload_id), error=type(exc).__name__)
        return False
    return True
