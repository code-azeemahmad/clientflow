"""Two workers run the same series' task at once. Real commits and two database connections,
which the rolled-back `db` fixture cannot provide."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime

import pytest
import redis
from sqlalchemy import select, update

from app.core.db import tenant_session
from app.modules.outbox.models import OutboxMessage
from app.modules.recurrence import service as recurrence
from app.modules.requests.models import DocumentRequest, RequestSeries
from app.workers.tasks import emails as email_tasks
from tests.factories import (
    make_client,
    make_firm,
    make_request,
    make_request_item,
    make_series,
    make_staff,
)


def test_two_tasks_for_one_series_create_one_request(
    migrated_app: object, valkey_client: redis.Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(email_tasks, "enqueue_email", lambda *_args: True)
    monkeypatch.setattr(recurrence, "is_working_time", lambda *_args: True)
    boundary = datetime.now(UTC).date().replace(day=1)  # due since the start of the month
    firm_id = make_firm()
    staff_id = make_staff(firm_id)
    client_id = make_client(firm_id)
    series_id = make_series(
        firm_id,
        client_id,
        recurrence="quarterly",
        anchor_date=date(2020, boundary.month, 1),
        next_period_start=boundary,
    )
    request_id = make_request(
        firm_id,
        client_id,
        staff_id,
        series_id=series_id,
        period_start=date(2020, 1, 1),
        reminders_enabled=False,
    )
    make_request_item(firm_id, request_id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        for run in [pool.submit(recurrence.generate_next, firm_id, series_id) for _ in range(2)]:
            run.result(timeout=20)

    with tenant_session(firm_id) as db:
        assert len(db.scalars(select(DocumentRequest)).all()) == 2
        assert len(db.scalars(select(OutboxMessage)).all()) == 1
        # Committed for good: the other tests' scans must not find it.
        db.execute(update(RequestSeries).values(active=False))
