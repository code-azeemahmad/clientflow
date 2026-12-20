"""The Celery application: `celery -A app.workers.celery_app worker|beat`.

Settings are read on first use of the configuration, not at import, so importing a task
module (the API does, to enqueue) needs no broker. Schedules and job state live in Postgres
(D-09): `beat` only triggers scans.
"""

from typing import Any

from celery import Celery, Task, signals
from celery.worker.request import Request
from kombu.entity import Queue

from app.core.config import get_settings
from app.core.logging import REDACTED, configure_logging
from app.core.valkey import ValkeyNotConfiguredError

QUEUES = ("default", "emails", "ai")
TASK_MODULES = (
    "app.workers.tasks.classification",
    "app.workers.tasks.emails",
    "app.workers.tasks.portal",
    "app.workers.tasks.recurrence",
    "app.workers.tasks.reminders",
    "app.workers.tasks.uploads",
)
# Fail fast when Valkey is unreachable: publishing happens inside API requests.
BROKER_SOCKET_TIMEOUT_SECONDS = 5.0
TASK_SOFT_TIME_LIMIT_SECONDS = 270
TASK_TIME_LIMIT_SECONDS = 300
PURGE_PORTAL_SESSIONS_EVERY_SECONDS = 3600
EXPIRE_PENDING_UPLOADS_EVERY_SECONDS = 3600
REQUEUE_STALE_EMAILS_EVERY_SECONDS = 300
SCAN_REMINDERS_EVERY_SECONDS = 300
GENERATE_RECURRENCES_EVERY_SECONDS = 3600


class RedactedRequest(Request):  # type: ignore[misc]  # celery has no type hints
    """What `celery inspect` reports for a task: never the raw `args`/`kwargs`."""

    def info(self, safe: bool = False) -> Any:
        return super().info(safe=True)


class SensitiveArgsTask(Task):  # type: ignore[misc]
    """For tasks whose arguments hold tokens or addresses.

    Celery copies a repr of the arguments into message headers, which its logs and events
    show: overriding `apply_async` also covers `retry()`, which publishes anew. `inspect`
    reads the arguments themselves, so `RedactedRequest` covers that. The message body in
    Valkey still holds them.
    """

    Request = RedactedRequest

    def apply_async(self, args: Any = None, kwargs: Any = None, **options: Any) -> Any:
        options |= {"argsrepr": REDACTED, "kwargsrepr": REDACTED}
        return super().apply_async(args, kwargs, **options)


def celery_settings() -> dict[str, Any]:
    settings = get_settings()
    if settings.valkey_url is not None:
        broker_url = settings.valkey_url.get_secret_value()
    elif settings.app_env == "test":
        broker_url = "memory://"
    else:  # Celery would otherwise fall back to a RabbitMQ on localhost
        raise ValkeyNotConfiguredError("VALKEY_URL is not set")
    return {
        "broker_url": broker_url,
        "broker_connection_retry_on_startup": True,
        "broker_transport_options": {
            "socket_timeout": BROKER_SOCKET_TIMEOUT_SECONDS,
            "socket_connect_timeout": BROKER_SOCKET_TIMEOUT_SECONDS,
        },
        "task_queues": [Queue(name, routing_key=name) for name in QUEUES],  # type: ignore[no-untyped-call]
        "task_default_queue": "default",
        "task_create_missing_queues": False,  # a mistyped queue name fails loudly
        "task_routes": {"emails.*": {"queue": "emails"}, "classification.*": {"queue": "ai"}},
        "task_annotations": {
            "classification.validate": {
                "acks_late": True,
                "reject_on_worker_lost": True,
                "rate_limit": settings.ai_rate_limit,  # per worker, and one serves the queue
            }
        },
        "task_serializer": "json",
        "accept_content": ["json"],
        "task_ignore_result": True,
        "task_soft_time_limit": TASK_SOFT_TIME_LIMIT_SECONDS,
        "task_time_limit": TASK_TIME_LIMIT_SECONDS,
        "timezone": "UTC",
        # Scans only (D-09): each task finds its own work in Postgres.
        "beat_schedule": {
            "portal-purge-expired-sessions": {
                "task": "portal.purge_expired_sessions",
                "schedule": PURGE_PORTAL_SESSIONS_EVERY_SECONDS,
            },
            "uploads-expire-pending": {
                "task": "uploads.expire_pending",
                "schedule": EXPIRE_PENDING_UPLOADS_EVERY_SECONDS,
            },
            "reminders-scan-due": {
                "task": "reminders.scan_due",
                "schedule": SCAN_REMINDERS_EVERY_SECONDS,
            },
            "recurrence-generate-due": {
                "task": "recurrence.generate_due",
                "schedule": GENERATE_RECURRENCES_EVERY_SECONDS,
            },
            "emails-requeue-stale": {
                "task": "emails.requeue_stale",
                "schedule": REQUEUE_STALE_EMAILS_EVERY_SECONDS,
            },
        },
        # Celery would wrap our JSON log lines in its own text format.
        "worker_redirect_stdouts": False,
    }


celery_app = Celery("clientflow", include=list(TASK_MODULES))
celery_app.add_defaults(celery_settings)


@signals.setup_logging.connect  # type: ignore[untyped-decorator]
def _configure_worker_logging(**_kwargs: Any) -> None:
    """Connecting this stops Celery replacing the root logger (and its secret scrubbing)."""
    configure_logging()
