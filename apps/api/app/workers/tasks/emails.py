"""Email tasks. Auth emails carry tokens, so they travel as task arguments, not the outbox;
everything else is an outbox row, and its task takes ids."""

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from uuid import UUID

import structlog
from celery import Task
from kombu.exceptions import OperationalError

from app.integrations.email.base import EmailError, EmailRejectedError
from app.modules.auth import emails as auth_emails
from app.modules.auth.emails import EMAIL_LIFETIMES, AuthEmailKind
from app.modules.outbox import service as outbox
from app.workers.celery_app import SensitiveArgsTask, celery_app

log = structlog.get_logger()

MAX_RETRIES = 5
FIRST_RETRY_DELAY_SECONDS = 10  # then 20, 40, 80, 160


@celery_app.task(  # type: ignore[untyped-decorator]  # celery has no type hints
    name="emails.send_auth_email",
    base=SensitiveArgsTask,
    bind=True,
    max_retries=MAX_RETRIES,
    soft_time_limit=45,
    time_limit=60,
)
def send_auth_email(self: Task, kind: str, to: str, context: dict[str, str]) -> None:
    try:
        # The task id survives retries, so the provider drops a duplicate send.
        auth_emails.send_auth_email(kind, to, context, idempotency_key=self.request.id)
    except EmailRejectedError:
        raise
    except EmailError as exc:
        delay = FIRST_RETRY_DELAY_SECONDS * 2**self.request.retries
        raise self.retry(exc=exc, countdown=delay) from None
    log.info("auth_email_sent", kind=kind, task_id=self.request.id)


def enqueue_auth_email(kind: AuthEmailKind, to: str, context: Mapping[str, str]) -> bool:
    """For services, after their transaction commits (the token row must exist first).

    A message that waits longer than its link lives is dropped instead of sent.

    Returns False, without raising, when the broker is unreachable: a 500 only for addresses
    that get an email would reveal which accounts exist. The user can ask for a new link.
    """
    try:
        send_auth_email.apply_async(
            args=(kind.value, to, dict(context)),
            expires=EMAIL_LIFETIMES[kind].total_seconds(),
        )
    except OperationalError as exc:  # its text can quote the broker URL: log the type only
        log.error("auth_email_enqueue_failed", kind=kind.value, error=type(exc).__name__)
        return False
    return True


@celery_app.task(  # type: ignore[untyped-decorator]  # celery has no type hints
    name="emails.send",
    bind=True,
    max_retries=MAX_RETRIES,
    soft_time_limit=45,
    time_limit=60,
)
def send_email(self: Task, firm_id: str, message_id: str) -> None:
    try:
        outbox.deliver(UUID(firm_id), UUID(message_id))
    except EmailError as exc:
        # Out of retries the row stays `queued`, and `requeue_stale` picks it up again.
        delay = FIRST_RETRY_DELAY_SECONDS * 2**self.request.retries
        raise self.retry(exc=exc, countdown=delay) from None


def enqueue_email(firm_id: UUID, message_id: UUID, delay: timedelta = timedelta(0)) -> bool:
    """For services, after their transaction commits. Returns False, without raising, when the
    broker is unreachable: the row is committed and `requeue_stale` sends it later."""
    try:
        send_email.apply_async(
            args=(str(firm_id), str(message_id)),
            countdown=delay.total_seconds(),
            # A message stuck longer in the queue is queued again by then.
            expires=outbox.STALE_AFTER.total_seconds(),
        )
    except OperationalError as exc:  # its text can quote the broker URL: log the type only
        log.error("email_enqueue_failed", message_id=str(message_id), error=type(exc).__name__)
        return False
    return True


@celery_app.task(name="emails.requeue_stale", soft_time_limit=120, time_limit=150)  # type: ignore[untyped-decorator]  # celery has no type hints
def requeue_stale() -> None:
    queued = 0
    for firm_id, message_id in outbox.stale_queued(datetime.now(UTC)):
        if not enqueue_email(firm_id, message_id):
            break  # the broker is down: the next run tries again
        queued += 1
    log.info("stale_emails_requeued", count=queued)
