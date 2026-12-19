"""The AI check of each clean upload (queue `ai`). Its rate limit comes from `AI_RATE_LIMIT`
(`celery_app.celery_settings`)."""

from typing import Any
from uuid import UUID

import structlog
from celery import Task
from celery.exceptions import TimeLimitExceeded
from kombu.exceptions import OperationalError
from sqlalchemy.exc import OperationalError as DatabaseUnavailableError

from app.core.errors import RateLimitedError
from app.core.ratelimit import Rate, enforce, identity
from app.integrations.llm.base import ValidatorUnavailableError
from app.integrations.storage.base import StorageError
from app.modules.classification import service
from app.workers.celery_app import celery_app

log = structlog.get_logger()

VALIDATE_TASK = "classification.validate"
GIVE_UP_TASK = "classification.give_up"
MAX_RETRIES = 3
RETRY_SECONDS = 60  # then 120, 240: past a per-minute limit
# A worker that dies gives its task back (`reject_on_worker_lost`), without end if the file itself
# kills it. Far longer than the hour after which the broker hands out a dead container's tasks.
REDELIVERIES = Rate(2, 86400)
SOFT_TIME_LIMIT = 150  # two calls of 45 s, fetching and reading the file


def enqueue_validation(firm_id: UUID, upload_id: UUID, replaces: UUID | None = None) -> bool:
    """For services, after the commit, when the firm has AI checks on. Ids only. False, without
    raising, when the broker is unreachable: the file is then reviewed without a check."""
    args = (str(firm_id), str(upload_id), str(replaces) if replaces else None)
    try:
        celery_app.send_task(VALIDATE_TASK, args=args)
    except (OperationalError, OSError) as exc:  # text can quote the broker URL: type only
        log.error("validation_enqueue_failed", upload_id=str(upload_id), error=type(exc).__name__)
        return False
    return True


class ValidateTask(Task):  # type: ignore[misc]  # celery has no type hints
    def on_failure(self, exc: Any, task_id: Any, args: Any, kwargs: Any, einfo: Any) -> None:
        """Killed at the hard limit (pypdf can swallow the soft one): nothing in the task could
        record it. This runs in the worker's main process, whose database connections its
        children would inherit, so a task of its own does."""
        if isinstance(exc, TimeLimitExceeded):
            celery_app.send_task(GIVE_UP_TASK, args=tuple(args))


@celery_app.task(name=GIVE_UP_TASK)  # type: ignore[untyped-decorator]
def give_up(firm_id: str, upload_id: str, replaces: str | None = None) -> None:
    old = UUID(replaces) if replaces else None
    service.record_failure(UUID(firm_id), UUID(upload_id), "check_failed", old)


@celery_app.task(  # type: ignore[untyped-decorator]
    name=VALIDATE_TASK,
    base=ValidateTask,
    bind=True,
    max_retries=MAX_RETRIES,
    soft_time_limit=SOFT_TIME_LIMIT,
    time_limit=SOFT_TIME_LIMIT + 30,
)
def validate(self: Any, firm_id: str, upload_id: str, replaces: str | None = None) -> None:
    firm, upload, old = UUID(firm_id), UUID(upload_id), UUID(replaces) if replaces else None
    if _redelivered_too_often(self.request, upload_id):
        log.error("classification_worker_lost", upload_id=upload_id)
        service.record_failure(firm, upload, "check_failed", old)
        return
    try:
        service.validate_upload(firm, upload, old)
    except (ValidatorUnavailableError, StorageError, DatabaseUnavailableError) as exc:
        if self.request.retries < MAX_RETRIES:
            raise self.retry(countdown=RETRY_SECONDS * 2**self.request.retries) from None
        log.error("classification_gave_up", upload_id=upload_id, error=type(exc).__name__)
        unavailable = isinstance(exc, ValidatorUnavailableError)
        service.record_failure(
            firm, upload, "provider_unavailable" if unavailable else "check_failed", old
        )
    except Exception:  # a bug, or the soft time limit: staff must not wait for a result
        service.record_failure(firm, upload, "check_failed", old)
        raise


def _redelivered_too_often(request: Any, upload_id: str) -> bool:
    if not (request.delivery_info or {}).get("redelivered"):
        return False
    try:
        enforce("ai_redelivery", REDELIVERIES, identity(upload_id), fail_open=True)
    except RateLimitedError:
        return True
    return False
