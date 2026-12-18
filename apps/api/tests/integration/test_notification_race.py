"""A member is removed while an event notifies them. Real commits and two database connections,
which the rolled-back `db` fixture cannot provide."""

import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.db import tenant_session
from app.modules.firms.models import Membership
from app.modules.notifications.models import Notification
from app.modules.notifications.service import notify_request
from app.modules.requests.models import DocumentRequest
from app.modules.requests.service import load_request
from tests.factories import make_client, make_firm, make_request, make_staff

WAIT_SECONDS = 10


def _remove(firm_id: UUID, user_id: UUID) -> None:
    """Deletes the membership, then (FK action) unassigns their requests."""
    with tenant_session(firm_id) as db:
        db.execute(delete(Membership).where(Membership.user_id == user_id))


def _wait_until_locked(db: Session, user_id: UUID) -> None:
    """Until the other connection holds the membership row (probed without keeping a lock)."""
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        probe = db.begin_nested()
        free = db.execute(
            select(Membership.user_id)
            .where(Membership.user_id == user_id)
            .with_for_update(read=True, key_share=True, skip_locked=True)
        ).first()
        probe.rollback()
        if free is None:
            return
        time.sleep(0.02)
    raise AssertionError("the removal never took the membership row")


def test_notifying_a_member_being_removed_neither_deadlocks_nor_fails(migrated_app: object) -> None:
    firm_id = make_firm()
    owner_id, leaver_id = make_staff(firm_id), make_staff(firm_id, "staff")
    request_id = make_request(
        firm_id, make_client(firm_id), owner_id, status="in_progress", assigned_user_id=leaver_id
    )

    with ThreadPoolExecutor(max_workers=1) as pool:
        with tenant_session(firm_id) as db:
            request = load_request(db, firm_id, request_id, lock=True)
            removal = pool.submit(_remove, firm_id, leaver_id)
            _wait_until_locked(db, leaver_id)  # it now waits for our request row

            notified = notify_request(db, request, "upload_received")

        removal.result(timeout=WAIT_SECONDS)

    assert notified == 1  # everyone else, instead of the assignee who is leaving
    with tenant_session(firm_id) as db:
        assert db.scalars(select(Notification.user_id)).all() == [owner_id]
        assert db.execute(select(DocumentRequest.assigned_user_id)).scalar_one() is None
