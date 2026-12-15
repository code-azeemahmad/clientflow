"""Email tasks. Auth emails carry tokens, so they travel as task arguments, not the outbox."""

from collections.abc import Mapping

import structlog
from celery import Task
from kombu.exceptions import OperationalError

from app.integrations.email.base import EmailError, EmailRejectedError
from app.modules.auth import emails as auth_emails
from app.modules.auth.emails import EMAIL_LIFETIMES, AuthEmailKind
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
