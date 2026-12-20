"""When an AI check is queued, and how many a firm may queue. Never imports FastAPI.

All firms share one provider quota, so each has an hourly and a daily limit (owner 2026-12-19).
"""

from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import RateLimitedError
from app.core.plans import (
    AI_CHECKS_PER_FIRM_DAILY_RATE,
    AI_CHECKS_PER_FIRM_HOURLY_RATE,
    AI_RECHECK_PER_UPLOAD_RATE,
)
from app.core.ratelimit import Check, enforce_all, identity, parse_rate
from app.modules.firms.models import Firm

log = structlog.get_logger()


def ai_checks_on(db: Session, firm_id: UUID) -> bool:
    return db.execute(select(Firm.ai_enabled).where(Firm.id == firm_id)).scalar_one()


def queue_automatic_check(firm_id: UUID, upload_id: UUID) -> None:
    """After the commit. With the broker down or the firm over its limit, staff review the file
    without a check."""
    try:
        _queue(firm_id, upload_id, None, [])
    except RateLimitedError:
        log.warning("ai_check_skipped_over_limit", firm_id=str(firm_id), upload_id=str(upload_id))


def queue_recheck(firm_id: UUID, upload_id: UUID, replaces: UUID | None) -> bool:
    """Asked for by staff. False when the broker is unreachable; `RateLimitedError` over the
    firm's limit or the file's own. `replaces`: the result to check again in spite of."""
    rate = parse_rate(AI_RECHECK_PER_UPLOAD_RATE)
    per_file = Check("ai.recheck", rate, identity(str(firm_id), str(upload_id)))
    return _queue(firm_id, upload_id, replaces, [per_file])


def _queue(firm_id: UUID, upload_id: UUID, replaces: UUID | None, limits: list[Check]) -> bool:
    from app.workers.tasks.classification import (  # noqa: PLC0415 - tasks import services
        enqueue_validation,
    )

    firm = identity(str(firm_id))
    all_limits = [
        *limits,
        Check("ai.firm_hourly", parse_rate(AI_CHECKS_PER_FIRM_HOURLY_RATE), firm),
        Check("ai.firm_daily", parse_rate(AI_CHECKS_PER_FIRM_DAILY_RATE), firm),
    ]
    enforce_all(all_limits, fail_open=True)  # Valkey is the broker too: queueing then fails
    return enqueue_validation(firm_id, upload_id, replaces)
