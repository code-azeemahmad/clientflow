"""Recurring requests: beat triggers the scan, which queues one task per due series."""

from datetime import UTC, datetime
from uuid import UUID

import structlog
from kombu.exceptions import OperationalError

from app.modules.recurrence import service
from app.workers.celery_app import GENERATE_RECURRENCES_EVERY_SECONDS, celery_app

log = structlog.get_logger()


@celery_app.task(name="recurrence.generate_one", soft_time_limit=45, time_limit=60)  # type: ignore[untyped-decorator]  # celery has no type hints
def generate_one(firm_id: str, series_id: str) -> None:
    # No retry: a series whose task failed is still due, and the next scan finds it.
    service.generate_next(UUID(firm_id), UUID(series_id))


@celery_app.task(name="recurrence.generate_due", soft_time_limit=120, time_limit=150)  # type: ignore[untyped-decorator]  # celery has no type hints
def generate_due() -> None:
    queued = 0
    for firm_id, series_id in service.due_series(datetime.now(UTC)):
        try:
            # Still waiting at the next scan: that one queues it again.
            generate_one.apply_async(
                args=(str(firm_id), str(series_id)), expires=GENERATE_RECURRENCES_EVERY_SECONDS
            )
        except OperationalError as exc:  # its text can quote the broker URL: log the type only
            log.error("recurrence_enqueue_failed", error=type(exc).__name__)
            break
        queued += 1
    log.info("recurrences_scanned", due=queued)
