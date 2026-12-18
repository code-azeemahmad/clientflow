"""Portal tasks: hourly cleanup of expired portal sessions (client sessions and previews)."""

from datetime import UTC, datetime

import structlog

from app.modules.portal import sessions
from app.workers.celery_app import celery_app

log = structlog.get_logger()


@celery_app.task(name="portal.purge_expired_sessions", soft_time_limit=120, time_limit=150)  # type: ignore[untyped-decorator]  # celery has no type hints
def purge_expired_sessions() -> None:
    deleted = sessions.purge_all_expired(datetime.now(UTC))
    log.info("portal_sessions_purged", count=deleted)
