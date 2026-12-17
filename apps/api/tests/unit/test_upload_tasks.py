"""Queueing a scan never fails the request that completed the upload."""

from uuid import uuid4

import pytest
from kombu.exceptions import OperationalError

from app.workers.tasks import uploads


@pytest.mark.parametrize("error", [OperationalError("broker down"), ConnectionRefusedError()])
def test_a_broker_failure_is_reported_not_raised(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise error

    monkeypatch.setattr(uploads.celery_app, "send_task", fail)

    assert uploads.enqueue_scan(uuid4(), uuid4()) is False


def test_the_scan_gets_ids_only(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, tuple[str, ...]]] = []
    monkeypatch.setattr(
        uploads.celery_app, "send_task", lambda name, args: sent.append((name, args))
    )
    firm_id, upload_id = uuid4(), uuid4()

    assert uploads.enqueue_scan(firm_id, upload_id) is True
    assert sent == [("uploads.scan", (str(firm_id), str(upload_id)))]
