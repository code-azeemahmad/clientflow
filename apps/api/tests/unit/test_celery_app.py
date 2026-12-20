"""The Celery app: queues, serialisation, broker settings and logging."""

import logging

import pytest
from celery import signals

from app.core.config import get_settings
from app.core.valkey import ValkeyNotConfiguredError
from app.workers.celery_app import celery_app, celery_settings


def test_queues_and_routing() -> None:
    conf = celery_app.conf

    assert {queue.name for queue in conf.task_queues} == {"default", "emails", "ai"}
    assert all(queue.routing_key == queue.name for queue in conf.task_queues)
    assert conf.task_default_queue == "default"
    assert celery_app.amqp.router.route({}, "emails.send_auth_email")["queue"].name == "emails"
    assert celery_app.amqp.router.route({}, "classification.validate")["queue"].name == "ai"
    assert celery_app.amqp.router.route({}, "reminders.scan_due")["queue"].name == "default"
    assert conf.task_create_missing_queues is False


def test_only_json_is_accepted() -> None:
    assert celery_app.conf.task_serializer == "json"
    assert list(celery_app.conf.accept_content) == ["json"]


def test_only_ai_tasks_ack_late() -> None:
    assert celery_app.conf.task_acks_late is False
    assert celery_app.conf.task_annotations == {
        "classification.validate": {
            "acks_late": True,
            "reject_on_worker_lost": True,
            "rate_limit": "10/m",
        }
    }


def test_beat_only_triggers_the_scans_and_results_are_not_stored() -> None:
    assert celery_app.conf.beat_schedule == {
        "portal-purge-expired-sessions": {
            "task": "portal.purge_expired_sessions",
            "schedule": 3600,
        },
        "uploads-expire-pending": {
            "task": "uploads.expire_pending",
            "schedule": 3600,
        },
        "reminders-scan-due": {"task": "reminders.scan_due", "schedule": 300},
        "recurrence-generate-due": {"task": "recurrence.generate_due", "schedule": 3600},
        "emails-requeue-stale": {"task": "emails.requeue_stale", "schedule": 300},
    }
    assert celery_app.conf.task_ignore_result is True
    assert celery_app.conf.result_backend is None


def test_tasks_are_registered() -> None:
    celery_app.loader.import_default_modules()

    assert "emails.send_auth_email" in celery_app.tasks
    assert "portal.purge_expired_sessions" in celery_app.tasks
    assert "classification.validate" in celery_app.tasks
    assert {"emails.send", "emails.requeue_stale"} <= set(celery_app.tasks)
    assert {"reminders.scan_due", "reminders.send_one"} <= set(celery_app.tasks)
    assert {"recurrence.generate_due", "recurrence.generate_one"} <= set(celery_app.tasks)


def test_broker_is_valkey(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VALKEY_URL", "redis://:pw@valkey:6379/0")
    get_settings.cache_clear()

    assert celery_settings()["broker_url"] == "redis://:pw@valkey:6379/0"


def test_missing_valkey_url_fails_instead_of_guessing_a_broker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "local")
    get_settings.cache_clear()

    with pytest.raises(ValkeyNotConfiguredError):
        celery_settings()


def test_worker_logging_goes_through_the_scrubbing_pipeline() -> None:
    root = logging.getLogger()
    for handler in list(root.handlers):
        if type(handler).__name__ == "_ClientFlowHandler":
            root.removeHandler(handler)

    signals.setup_logging.send(sender=None, loglevel=None, logfile=None, format="", colorize=False)

    assert any(type(handler).__name__ == "_ClientFlowHandler" for handler in root.handlers)
    assert celery_app.conf.worker_redirect_stdouts is False
