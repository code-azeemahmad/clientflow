"""Two AI checks of one upload finish together. Real commits and two database connections, which
the rolled-back `db` fixture cannot provide."""

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as NotDoneError

import pytest
from sqlalchemy import Engine, delete, select

from app.core.db import tenant_session
from app.modules.auth.models import User
from app.modules.classification import service
from app.modules.classification.models import Classification
from app.modules.firms.models import Firm
from app.modules.requests.models import DocumentRequest
from tests.factories import (
    make_client,
    make_firm,
    make_request,
    make_request_item,
    make_staff,
    make_upload,
)

FIRST_RESULT = {
    "provider": "fake",
    "model": "fake-1",
    "prompt_version": "v1",
    "expected_doc_type": "bank_statement",
    "decision": "verified",
}


def test_the_second_of_two_runs_waits_and_stores_nothing(
    migrated_app: object, superuser_db: Engine
) -> None:
    firm_id = make_firm()
    staff_id = make_staff(firm_id)
    request_id = make_request(firm_id, make_client(firm_id), staff_id, status="in_progress")
    item_id = make_request_item(firm_id, request_id, expected_doc_type="bank_statement")
    upload_id = make_upload(firm_id, request_id, item_id, status="clean")
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            with tenant_session(firm_id) as db:  # the first run, storing its result
                service._locked_request(db, firm_id, upload_id)
                second = pool.submit(
                    service.record_failure, firm_id, upload_id, "provider_unavailable"
                )
                with pytest.raises(NotDoneError):
                    second.result(timeout=1)
                db.add(Classification(**FIRST_RESULT, firm_id=firm_id, upload_id=upload_id))
            assert second.result(timeout=10) == "skipped"
        with tenant_session(firm_id) as db:
            assert db.scalars(select(Classification.decision)).all() == ["verified"]
    finally:  # later tests may expect empty tables
        with superuser_db.begin() as connection:
            connection.execute(delete(DocumentRequest).where(DocumentRequest.firm_id == firm_id))
            connection.execute(delete(Firm).where(Firm.id == firm_id))
            connection.execute(delete(User).where(User.id == staff_id))
