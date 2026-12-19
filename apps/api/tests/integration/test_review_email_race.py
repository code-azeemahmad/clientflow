"""A client is archived while staff reject one of their items. Real commits and two database
connections, which the rolled-back `db` fixture cannot provide."""

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as NotDoneError
from uuid import UUID, uuid4

import pytest
import redis
from sqlalchemy import select

from app.core.db import tenant_session
from app.core.request_context import RequestMeta
from app.modules.auth.sessions import StaffContext
from app.modules.clients.models import Client
from app.modules.outbox.models import OutboxMessage
from app.modules.requests import items
from app.modules.requests.models import DocumentRequest
from app.modules.requests.schemas import ItemUpdate, RequestDetail
from app.workers.tasks import emails as email_tasks
from tests.factories import make_client, make_firm, make_request, make_request_item, make_staff

WAIT_SECONDS = 10


def test_a_rejection_waits_for_an_archive_without_holding_the_request(
    migrated_app: object, valkey_client: redis.Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The email references the client, whom an archive locks before the open requests."""
    monkeypatch.setattr(email_tasks, "enqueue_email", lambda *_args: True)
    firm_id = make_firm()
    staff_id = make_staff(firm_id)
    client_id = make_client(firm_id)
    request_id = make_request(firm_id, client_id, staff_id, status="in_progress")
    item_id: UUID = make_request_item(firm_id, request_id, status="received")
    staff = StaffContext(uuid4(), staff_id, firm_id, "owner", mfa_verified=True)
    changes = ItemUpdate(status="rejected", status_note="Wrong year.")

    def reject() -> RequestDetail:
        return items.update_item(staff, request_id, item_id, changes, RequestMeta(None, None))

    with ThreadPoolExecutor(max_workers=1) as pool:
        with tenant_session(firm_id) as db:
            db.execute(select(Client.id).where(Client.id == client_id).with_for_update())
            rejection = pool.submit(reject)
            with pytest.raises(NotDoneError):
                rejection.result(timeout=1)  # it waits for the client
            # The archive's next step: free, so there is no deadlock.
            db.execute(
                select(DocumentRequest.id)
                .where(DocumentRequest.id == request_id)
                .with_for_update(nowait=True)
            )
        rejection.result(timeout=WAIT_SECONDS)

    with tenant_session(firm_id) as db:
        assert db.scalars(select(OutboxMessage.kind)).all() == ["item_rejected"]
