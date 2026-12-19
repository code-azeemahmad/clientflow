"""Reminder tasks: beat triggers the scan, which queues one task per due request."""

from datetime import UTC, datetime
from uuid import UUID

import structlog
from kombu.exceptions import OperationalError

from app.modules.reminders import service
from app.workers.celery_app import SCAN_REMINDERS_EVERY_SECONDS, celery_app

log = structlog.get_logger()


@celery_app.task(name="reminders.send_one", soft_time_limit=45, time_limit=60)  # type: ignore[untyped-decorator]  # celery has no type hints
def send_one(firm_id: str, request_id: str) -> None:
    # No retry: a request whose task failed is still due, and the next scan finds it.
    service.send_due(UUID(firm_id), UUID(request_id))


@celery_app.task(name="reminders.scan_due", soft_time_limit=120, time_limit=150)  # type: ignore[untyped-decorator]  # celery has no type hints
def scan_due() -> None:
    queued = 0
    for firm_id, request_id in service.due_requests(datetime.now(UTC)):
        try:
            # Still waiting at the next scan: that one queues it again.
            send_one.apply_async(
                args=(str(firm_id), str(request_id)), expires=SCAN_REMINDERS_EVERY_SECONDS
            )
        except OperationalError as exc:  # its text can quote the broker URL: log the type only
            log.error("reminder_enqueue_failed", error=type(exc).__name__)
            break
        queued += 1
    log.info("reminders_scanned", due=queued)
