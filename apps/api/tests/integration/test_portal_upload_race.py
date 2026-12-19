"""Two presigns for one single-file item at the same moment (a double click). Real commits and
two database connections, which the rolled-back `db` fixture cannot provide."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.core.db import tenant_session
from app.core.errors import DomainError
from app.modules.portal import links
from app.modules.portal.sessions import PortalContext
from app.modules.uploads import service
from tests.factories import (
    make_client,
    make_firm,
    make_portal_link,
    make_request,
    make_request_item,
    make_staff,
)

ATTEMPTS = 10


def _presign(start: threading.Barrier, portal: PortalContext, item_id: object) -> str:
    start.wait(timeout=10)
    try:
        service.presign(portal, item_id, "a.pdf", "application/pdf", 100)  # type: ignore[arg-type]
    except DomainError as refused:
        return refused.code
    return "presigned"


def test_one_single_file_item_takes_one_of_two_concurrent_presigns(migrated_app: object) -> None:
    firm_id = make_firm()
    staff_id = make_staff(firm_id)
    client_id = make_client(firm_id)
    for attempt in range(ATTEMPTS):
        request_id = make_request(
            firm_id, client_id, staff_id, status="sent", sent_at=datetime.now(UTC)
        )
        item_id = make_request_item(firm_id, request_id, 0, allow_multiple=False)
        portal = PortalContext(
            session_id=uuid4(),
            firm_id=firm_id,
            request_id=request_id,
            link_id=make_portal_link(firm_id, request_id),
            client_id=client_id,
        )
        start = threading.Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = sorted(pool.map(_presign, [start, start], [portal, portal], [item_id] * 2))

        assert results == ["item_has_upload", "presigned"], f"attempt {attempt}"


def test_a_write_waits_for_a_link_being_revoked_and_is_refused(migrated_app: object) -> None:
    firm_id = make_firm()
    staff_id = make_staff(firm_id)
    client_id = make_client(firm_id)
    request_id = make_request(
        firm_id, client_id, staff_id, status="sent", sent_at=datetime.now(UTC)
    )
    item_id = make_request_item(firm_id, request_id, 0)
    portal = PortalContext(
        session_id=uuid4(),
        firm_id=firm_id,
        request_id=request_id,
        link_id=make_portal_link(firm_id, request_id),
        client_id=client_id,
    )
    start = threading.Barrier(1)

    with ThreadPoolExecutor(max_workers=1) as pool:
        # A changed client email revokes the links without locking their requests.
        with tenant_session(firm_id) as db:
            links.revoke_client_links(db, firm_id, client_id, datetime.now(UTC))
            write = pool.submit(_presign, start, portal, item_id)
            with pytest.raises(TimeoutError):
                write.result(timeout=0.5)  # waits for the revoke to commit
        assert write.result(timeout=10) == "unauthenticated"
