"""Portal links, portal sessions and uploads as clientflow_app (docs/database.md §3.3, D-31,
D-35): RLS, composite FKs (an upload's item and a session's link belong to the row's own
request), CHECKs, cascades and the pre-tenant functions `resolve_portal_token`,
`resolve_portal_session`, `stale_pending_uploads` and `stuck_scanning_uploads`. Schema-wide
RLS/definer checks: tests/security/test_rls_enforced.py.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.core.db import system_session, tenant_session
from app.modules.uploads.models import MAX_UPLOAD_BYTES, object_key
from tests.factories import (
    make_client,
    make_firm,
    make_portal_link,
    make_portal_session,
    make_request,
    make_request_item,
    make_staff,
    make_upload,
    make_user,
    new_token_hash,
)

pytestmark = pytest.mark.usefixtures("db")

TABLES = ("portal_links", "portal_sessions", "uploads")
PAST = datetime(2020, 1, 1, tzinfo=UTC)


def _request(firm: UUID, status: str = "sent", **values: Any) -> UUID:
    return make_request(
        firm, make_client(firm), created_by=make_staff(firm), status=status, **values
    )


def _firm_with_rows() -> tuple[UUID, dict[str, UUID]]:
    """A firm with one row in each table (the session is found by its token hash)."""
    firm = make_firm()
    request = _request(firm)
    link = make_portal_link(firm, request)
    token_hash = make_portal_session(firm, request, link_id=link)
    with tenant_session(firm) as db:
        session_id = db.execute(
            text("SELECT id FROM portal_sessions WHERE token_hash = :h"), {"h": token_hash}
        ).scalar_one()
    return firm, {
        "portal_links": link,
        "portal_sessions": session_id,
        "uploads": make_upload(firm, request, make_request_item(firm, request)),
    }


def _ids(firm: UUID | None, table: str) -> set[UUID]:
    session = tenant_session(firm) if firm else system_session()
    with session as db:
        return set(db.execute(text(f"SELECT id FROM {table}")).scalars())  # noqa: S608


def _count(firm: UUID, sql: str, **params: Any) -> int:
    with tenant_session(firm) as db:
        return int(db.execute(text(sql), params).scalar_one())


# --- RLS --------------------------------------------------------------------------------------


@pytest.mark.parametrize("table", TABLES)
def test_each_firm_sees_only_its_own_rows(table: str) -> None:
    firm_a, rows_a = _firm_with_rows()
    firm_b, rows_b = _firm_with_rows()

    assert _ids(firm_a, table) == {rows_a[table]}
    assert _ids(firm_b, table) == {rows_b[table]}
    assert _ids(None, table) == set()


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("statement", ["UPDATE", "DELETE"])
def test_another_firms_rows_cannot_be_changed(table: str, statement: str) -> None:
    """RLS filters UPDATE/DELETE silently: zero rows, not an error."""
    firm_a, rows_a = _firm_with_rows()
    firm_b, _ = _firm_with_rows()
    sql = {
        "UPDATE": f"UPDATE {table} SET created_at = now() WHERE id = :id",  # noqa: S608
        "DELETE": f"DELETE FROM {table} WHERE id = :id",  # noqa: S608
    }[statement]

    with tenant_session(firm_b) as db:
        changed = db.execute(text(sql), {"id": rows_a[table]}).rowcount  # type: ignore[attr-defined]

    assert changed == 0
    assert rows_a[table] in _ids(firm_a, table)


def test_a_row_cannot_be_written_for_another_firm() -> None:
    firm_a = make_firm()
    firm_b = make_firm()
    request_b = _request(firm_b)

    with pytest.raises(ProgrammingError, match="row-level security"), tenant_session(firm_a) as db:
        db.execute(
            text(
                "INSERT INTO portal_links (firm_id, request_id, token_hash, expires_at)"
                " VALUES (:f, :r, :h, now() + interval '1 day')"
            ),
            {"f": firm_b, "r": request_b, "h": new_token_hash()},
        )


# --- composite FKs (D-31, D-35) ---------------------------------------------------------------

Insert = Callable[[UUID, UUID, dict[str, UUID]], Any]
CROSS_LINKS: list[tuple[str, Insert, str]] = [
    (
        "link -> other firm's request",
        lambda firm, request, f: make_portal_link(firm, f["request"]),
        "fk_portal_links_firm_id_document_requests",
    ),
    (
        "session -> other firm's link",
        lambda firm, request, f: make_portal_session(firm, request, link_id=f["link"]),
        "fk_portal_sessions_firm_id_portal_links",
    ),
    (
        "session -> link of another request in the same firm",
        lambda firm, request, f: make_portal_session(
            firm, request, link_id=make_portal_link(firm, _request(firm))
        ),
        "fk_portal_sessions_firm_id_portal_links",
    ),
    (
        "session -> other firm's request",
        lambda firm, request, f: make_portal_session(
            firm, f["request"], created_by_staff=make_staff(firm)
        ),
        "fk_portal_sessions_firm_id_document_requests",
    ),
    (
        "preview by another firm's member",
        lambda firm, request, f: make_portal_session(firm, request, created_by_staff=f["member"]),
        "fk_portal_sessions_firm_id_memberships",
    ),
    (
        "preview by an account without a membership",
        lambda firm, request, f: make_portal_session(firm, request, created_by_staff=make_user()),
        "fk_portal_sessions_firm_id_memberships",
    ),
    (
        "upload -> other firm's request",
        lambda firm, request, f: make_upload(firm, f["request"]),
        "fk_uploads_firm_id_document_requests",
    ),
    (
        "upload -> other firm's item",
        lambda firm, request, f: make_upload(firm, request, f["item"]),
        "fk_uploads_firm_id_request_items",
    ),
    (
        "upload -> item of another request in the same firm",
        lambda firm, request, f: make_upload(
            firm, request, make_request_item(firm, _request(firm))
        ),
        "fk_uploads_firm_id_request_items",
    ),
]


@pytest.mark.parametrize(
    ("insert", "constraint"),
    [(insert, constraint) for _, insert, constraint in CROSS_LINKS],
    ids=[name for name, _, _ in CROSS_LINKS],
)
def test_rows_cannot_link_outside_their_firm_or_request(insert: Insert, constraint: str) -> None:
    """FK checks ignore RLS: only the composite FK stops these links."""
    firm_a, firm_b = make_firm(), make_firm()
    request_a = _request(firm_a)
    request_b = _request(firm_b)
    foreign = {
        "request": request_b,
        "link": make_portal_link(firm_b, request_b),
        "item": make_request_item(firm_b, request_b),
        "member": make_staff(firm_b),
    }

    with pytest.raises(IntegrityError, match=constraint):
        insert(firm_a, request_a, foreign)


# --- CHECK constraints --------------------------------------------------------------------------


def _upload_values(firm: UUID, request: UUID, upload_id: UUID) -> dict[str, Any]:
    return {"id": upload_id, "object_key": object_key(firm, request, upload_id)}


BAD_UPLOADS: list[tuple[str, Callable[[UUID, UUID, UUID], dict[str, Any]], str]] = [
    ("empty file", lambda f, r, u: {"size_bytes": 0}, "ck_uploads_size_bytes_range"),
    (
        "over 25 MiB",
        lambda f, r, u: {"size_bytes": MAX_UPLOAD_BYTES + 1},
        "ck_uploads_size_bytes_range",
    ),
    (
        "type outside the allow-list",
        lambda f, r, u: {"declared_content_type": "text/html"},
        "ck_uploads_declared_content_type",
    ),
    ("unknown status", lambda f, r, u: {"status": "uploaded"}, "ck_uploads_status"),
    (
        "unknown uploader",
        lambda f, r, u: {"uploaded_by_kind": "bot"},
        "ck_uploads_uploaded_by_kind",
    ),
    (
        "key under another firm",
        lambda f, r, u: {"object_key": object_key(uuid4(), r, u)},
        "ck_uploads_object_key_matches_ids",
    ),
    (
        "key under another request",
        lambda f, r, u: {"object_key": object_key(f, uuid4(), u)},
        "ck_uploads_object_key_matches_ids",
    ),
    (
        "key of another upload",
        lambda f, r, u: {"object_key": object_key(f, r, uuid4())},
        "ck_uploads_object_key_matches_ids",
    ),
    (
        "key with a suffix",
        lambda f, r, u: {"object_key": object_key(f, r, u) + "/../x"},
        "ck_uploads_object_key_matches_ids",
    ),
    (
        "staff upload without a user",
        lambda f, r, u: {"uploaded_by_kind": "staff"},
        "ck_uploads_staff_uploader",
    ),
    (
        "client upload naming a user",
        lambda f, r, u: {"uploaded_by_kind": "client", "uploaded_by_user": make_staff(f)},
        "ck_uploads_staff_uploader",
    ),
    (
        "deleted without deleted_at",
        lambda f, r, u: {"status": "deleted"},
        "ck_uploads_deleted_at_set",
    ),
    (
        "empty filename",
        lambda f, r, u: {"original_filename": ""},
        "ck_uploads_original_filename_length",
    ),
    (
        "filename over 255",
        lambda f, r, u: {"original_filename": "a" * 256},
        "ck_uploads_original_filename_length",
    ),
    (
        "detected type over 100",
        lambda f, r, u: {"detected_content_type": "a" * 101},
        "ck_uploads_detected_content_type_length",
    ),
    (
        "scan result over 500",
        lambda f, r, u: {"scan_result": "a" * 501},
        "ck_uploads_scan_result_length",
    ),
    (
        "negative page count",
        lambda f, r, u: {"page_count": -1},
        "ck_uploads_page_count_non_negative",
    ),
]


@pytest.mark.parametrize(
    ("values", "constraint"),
    [(values, constraint) for _, values, constraint in BAD_UPLOADS],
    ids=[name for name, _, _ in BAD_UPLOADS],
)
def test_upload_checks_reject_bad_values(
    values: Callable[[UUID, UUID, UUID], dict[str, Any]], constraint: str
) -> None:
    firm = make_firm()
    request = _request(firm)
    upload_id = uuid4()

    with pytest.raises(IntegrityError, match=constraint):
        make_upload(firm, request, id=upload_id, **values(firm, request, upload_id))


def test_upload_checks_accept_their_limits() -> None:
    firm = make_firm()
    request = _request(firm)
    staff = make_staff(firm)

    for size in (1, MAX_UPLOAD_BYTES):
        make_upload(firm, request, size_bytes=size, original_filename="a" * 255)
    for content_type in ("application/pdf", "image/jpeg", "image/png"):
        make_upload(firm, request, declared_content_type=content_type)
    make_upload(firm, request, uploaded_by_kind="staff", uploaded_by_user=staff)
    make_upload(firm, request, uploaded_by_kind="seed")
    make_upload(firm, request, status="deleted", deleted_at=datetime.now(UTC))
    make_upload(firm, request, page_count=0, scan_result="a" * 500, detected_content_type="a" * 100)

    assert _count(firm, "SELECT count(*) FROM uploads") == 9


def test_portal_checks_accept_their_limits() -> None:
    firm = make_firm()
    request = _request(firm)

    make_portal_session(firm, request, created_by_staff=make_staff(firm), user_agent="a" * 512)

    assert _count(firm, "SELECT count(*) FROM portal_sessions") == 1


@pytest.mark.parametrize(
    ("insert", "constraint"),
    [
        (
            lambda firm, request: make_portal_link(firm, request, token_hash=b"x" * 31),
            "ck_portal_links_token_hash_sha256",
        ),
        (
            lambda firm, request: make_portal_link(firm, request, use_count=-1),
            "ck_portal_links_use_count_non_negative",
        ),
        (
            lambda firm, request: make_portal_session(
                firm, request, created_by_staff=make_staff(firm), token_hash=b"x" * 33
            ),
            "ck_portal_sessions_token_hash_sha256",
        ),
        (
            lambda firm, request: make_portal_session(
                firm, request, created_by_staff=make_staff(firm), user_agent="a" * 513
            ),
            "ck_portal_sessions_user_agent_length",
        ),
        (
            make_portal_session,
            "ck_portal_sessions_link_xor_preview",
        ),
        (
            lambda firm, request: make_portal_session(
                firm,
                request,
                link_id=make_portal_link(firm, request),
                created_by_staff=make_staff(firm),
            ),
            "ck_portal_sessions_link_xor_preview",
        ),
    ],
    ids=[
        "link hash not 32 bytes",
        "negative use count",
        "session hash not 32 bytes",
        "user agent over 512",
        "session with neither link nor staff",
        "session with both link and staff",
    ],
)
def test_portal_checks_reject_bad_values(
    insert: Callable[[UUID, UUID], Any], constraint: str
) -> None:
    firm = make_firm()

    with pytest.raises(IntegrityError, match=constraint):
        insert(firm, _request(firm))


def test_token_hashes_are_unique() -> None:
    firm = make_firm()
    token_hash = new_token_hash()
    make_portal_link(firm, _request(firm), token_hash=token_hash)

    with pytest.raises(IntegrityError, match="uq_portal_links_token_hash"):
        make_portal_link(firm, _request(firm), token_hash=token_hash)


# --- one live link per request ----------------------------------------------------------------


def test_a_request_has_at_most_one_live_link() -> None:
    firm = make_firm()
    request = _request(firm)
    make_portal_link(firm, request)

    with pytest.raises(IntegrityError, match="uq_portal_links_live_request"):
        make_portal_link(firm, request)


def test_session_token_hashes_are_unique() -> None:
    firm = make_firm()
    request = _request(firm)
    token_hash = make_portal_session(firm, request, created_by_staff=make_staff(firm))

    with pytest.raises(IntegrityError, match="uq_portal_sessions_token_hash"):
        make_portal_session(firm, request, created_by_staff=make_staff(firm), token_hash=token_hash)


def test_an_expired_unrevoked_link_still_blocks_a_new_one() -> None:
    """Rotation must revoke the old link whatever its expiry (D-35)."""
    firm = make_firm()
    request = _request(firm)
    make_portal_link(firm, request, expires_at=PAST)

    with pytest.raises(IntegrityError, match="uq_portal_links_live_request"):
        make_portal_link(firm, request)


def test_a_new_link_is_allowed_once_the_old_one_is_revoked() -> None:
    firm = make_firm()
    request = _request(firm)
    make_portal_link(firm, request, revoked_at=datetime.now(UTC))
    make_portal_link(firm, request, revoked_at=datetime.now(UTC))
    make_portal_link(firm, request)

    assert _count(firm, "SELECT count(*) FROM portal_links WHERE request_id = :r", r=request) == 3


# --- cascades ---------------------------------------------------------------------------------


def test_deleting_an_item_keeps_its_uploads_without_the_item() -> None:
    firm = make_firm()
    request = _request(firm)
    item = make_request_item(firm, request)
    upload = make_upload(firm, request, item)

    with tenant_session(firm) as db:
        db.execute(text("DELETE FROM request_items WHERE id = :i"), {"i": item})
        row = db.execute(
            text("SELECT firm_id, request_id, item_id FROM uploads WHERE id = :u"), {"u": upload}
        ).one()

    assert tuple(row) == (firm, request, None)


def test_deleting_a_request_deletes_its_links_sessions_and_uploads() -> None:
    firm = make_firm()
    request = _request(firm)
    link = make_portal_link(firm, request)
    make_portal_session(firm, request, link_id=link)
    make_portal_session(firm, request, created_by_staff=make_staff(firm))
    make_upload(firm, request, make_request_item(firm, request))

    with tenant_session(firm) as db:
        db.execute(text("DELETE FROM document_requests WHERE id = :r"), {"r": request})

    for table in TABLES:
        assert _count(firm, f"SELECT count(*) FROM {table}") == 0, table  # noqa: S608


def test_deleting_a_link_deletes_its_sessions_only() -> None:
    firm = make_firm()
    request = _request(firm)
    link = make_portal_link(firm, request)
    make_portal_session(firm, request, link_id=link)
    preview = make_portal_session(firm, request, created_by_staff=make_staff(firm))

    with tenant_session(firm) as db:
        db.execute(text("DELETE FROM portal_links WHERE id = :l"), {"l": link})

    assert _count(firm, "SELECT count(*) FROM portal_sessions") == 1
    assert (
        _count(firm, "SELECT count(*) FROM portal_sessions WHERE token_hash = :h", h=preview) == 1
    )


def test_removing_a_member_ends_their_previews() -> None:
    firm = make_firm()
    request = _request(firm)
    member = make_staff(firm, role="staff")
    make_portal_session(firm, request, created_by_staff=member)

    with tenant_session(firm) as db:
        db.execute(text("DELETE FROM memberships WHERE user_id = :u"), {"u": member})

    assert _count(firm, "SELECT count(*) FROM portal_sessions") == 0


# --- resolve_portal_token(p_hash) ---------------------------------------------------------------


def _resolve_token(token_hash: bytes) -> list[tuple[UUID, UUID, UUID, UUID]]:
    with system_session() as db:
        rows = db.execute(text("SELECT * FROM resolve_portal_token(:h)"), {"h": token_hash}).all()
    return [(row.link_id, row.firm_id, row.request_id, row.client_id) for row in rows]


def _set_firm(firm: UUID, sql: str) -> None:
    with tenant_session(firm) as db:
        db.execute(text(f"UPDATE firms SET {sql} WHERE id = :f"), {"f": firm})  # noqa: S608


def test_resolve_portal_token_returns_the_live_link_and_the_requests_client() -> None:
    firm = make_firm()
    client = make_client(firm)
    request = make_request(firm, client, created_by=make_staff(firm), status="in_progress")
    token_hash = new_token_hash()
    link = make_portal_link(firm, request, token_hash=token_hash)

    assert _resolve_token(token_hash) == [(link, firm, request, client)]


@pytest.mark.parametrize("status", ["sent", "in_progress", "complete"])
def test_resolve_portal_token_opens_sent_and_finished_requests(status: str) -> None:
    firm = make_firm()
    token_hash = new_token_hash()
    make_portal_link(firm, _request(firm, status=status), token_hash=token_hash)

    assert len(_resolve_token(token_hash)) == 1


DEAD_LINKS: list[tuple[str, Callable[[UUID, bytes], None]]] = [
    ("unknown hash", lambda firm, h: None),
    (
        "revoked link",
        lambda firm, h: make_portal_link(
            firm, _request(firm), token_hash=h, revoked_at=datetime.now(UTC)
        ),
    ),
    (
        "expired link",
        lambda firm, h: make_portal_link(firm, _request(firm), token_hash=h, expires_at=PAST),
    ),
    (
        "draft request",
        lambda firm, h: make_portal_link(firm, _request(firm, status="draft"), token_hash=h),
    ),
    (
        "cancelled request",
        lambda firm, h: make_portal_link(firm, _request(firm, status="cancelled"), token_hash=h),
    ),
    (
        "deleted firm",
        lambda firm, h: (
            make_portal_link(firm, _request(firm), token_hash=h),
            _set_firm(firm, "deleted_at = now()"),
        ),
    ),
    (
        "expired demo firm",
        lambda firm, h: (
            make_portal_link(firm, _request(firm), token_hash=h),
            _set_firm(firm, "is_demo = true, demo_expires_at = '2020-01-01'"),
        ),
    ),
]


@pytest.mark.parametrize("setup", [s for _, s in DEAD_LINKS], ids=[n for n, _ in DEAD_LINKS])
def test_resolve_portal_token_returns_nothing_for_a_dead_link(
    setup: Callable[[UUID, bytes], None],
) -> None:
    firm = make_firm()
    token_hash = new_token_hash()
    setup(firm, token_hash)

    assert _resolve_token(token_hash) == []


# --- resolve_portal_session(p_hash) -------------------------------------------------------------


def _resolve_session(token_hash: bytes) -> list[tuple[UUID, UUID]]:
    with system_session() as db:
        rows = db.execute(text("SELECT * FROM resolve_portal_session(:h)"), {"h": token_hash}).all()
    return [(row.firm_id, row.request_id) for row in rows]


def test_resolve_portal_session_returns_a_client_session() -> None:
    firm = make_firm()
    request = _request(firm)
    token_hash = make_portal_session(firm, request, link_id=make_portal_link(firm, request))

    assert _resolve_session(token_hash) == [(firm, request)]


def test_resolve_portal_session_returns_a_staff_preview_of_a_draft() -> None:
    firm = make_firm()
    request = _request(firm, status="draft")
    token_hash = make_portal_session(firm, request, created_by_staff=make_staff(firm))

    assert _resolve_session(token_hash) == [(firm, request)]


def _link_session(firm: UUID, status: str = "sent", **link_values: Any) -> bytes:
    request = _request(firm, status=status)
    return make_portal_session(
        firm, request, link_id=make_portal_link(firm, request, **link_values)
    )


DEAD_SESSIONS: list[tuple[str, Callable[[UUID], bytes]]] = [
    (
        "expired session",
        lambda firm: make_portal_session(
            firm, _request(firm), created_by_staff=make_staff(firm), expires_at=PAST
        ),
    ),
    ("revoked link", lambda firm: _link_session(firm, revoked_at=datetime.now(UTC))),
    ("expired link", lambda firm: _link_session(firm, expires_at=PAST)),
    ("cancelled request", lambda firm: _link_session(firm, status="cancelled")),
    ("draft request, client session", lambda firm: _link_session(firm, status="draft")),
    (
        "cancelled request, preview",
        lambda firm: make_portal_session(
            firm, _request(firm, status="cancelled"), created_by_staff=make_staff(firm)
        ),
    ),
]


@pytest.mark.parametrize("setup", [s for _, s in DEAD_SESSIONS], ids=[n for n, _ in DEAD_SESSIONS])
def test_resolve_portal_session_returns_nothing_for_a_dead_session(
    setup: Callable[[UUID], bytes],
) -> None:
    token_hash = setup(make_firm())

    assert _resolve_session(token_hash) == []


@pytest.mark.parametrize(
    "firm_change", ["deleted_at = now()", "is_demo = true, demo_expires_at = '2020-01-01'"]
)
def test_resolve_portal_session_returns_nothing_in_a_dead_firm(firm_change: str) -> None:
    firm = make_firm()
    token_hash = _link_session(firm)
    _set_firm(firm, firm_change)

    assert _resolve_session(token_hash) == []


def test_resolve_portal_session_returns_nothing_for_an_unknown_hash() -> None:
    assert _resolve_session(new_token_hash()) == []


# --- undeleted_upload_objects(p_before, p_limit) ------------------------------------------------


def _undeleted(before: datetime, limit: int = 100_000) -> list[tuple[UUID, UUID]]:
    with system_session() as db:
        rows = db.execute(
            text("SELECT * FROM undeleted_upload_objects(:b, :n)"), {"b": before, "n": limit}
        ).all()
    return [(row.firm_id, row.upload_id) for row in rows]


def test_undeleted_upload_objects_returns_old_removed_uploads_across_firms() -> None:
    firm_a, firm_b = make_firm(), make_firm()
    old = CUTOFF - timedelta(minutes=1)
    infected = make_upload(firm_a, _request(firm_a), created_at=old, status="infected")
    deleted = make_upload(
        firm_b, _request(firm_b), created_at=old, status="deleted", deleted_at=old
    )
    make_upload(firm_a, _request(firm_a), created_at=old, status="clean")
    make_upload(firm_a, _request(firm_a), created_at=CUTOFF, status="infected")
    make_upload(firm_a, _request(firm_a), created_at=old, status="abandoned", completed_at=CUTOFF)
    make_upload(firm_a, _request(firm_a), created_at=old, status="abandoned", object_deleted_at=old)
    _set_firm(firm_b, "deleted_at = now()")  # a deleted firm's objects still go

    found = {row for row in _undeleted(CUTOFF) if row[0] in (firm_a, firm_b)}

    assert found == {(firm_a, infected), (firm_b, deleted)}
    assert _undeleted(CUTOFF, limit=0) == []


@pytest.mark.parametrize("status", ["pending_upload", "scanning", "clean"])
def test_a_live_upload_cannot_be_stamped_as_removed(status: str) -> None:
    firm = make_firm()

    with pytest.raises(IntegrityError, match="object_deleted_only_when_removed"):
        make_upload(firm, _request(firm), status=status, object_deleted_at=CUTOFF)


# --- stale_pending_uploads(p_before, p_limit) ---------------------------------------------------

CUTOFF = datetime(2026, 3, 1, 12, tzinfo=UTC)


def _stale(before: datetime, limit: int = 100_000) -> list[tuple[UUID, UUID]]:
    with system_session() as db:
        rows = db.execute(
            text("SELECT * FROM stale_pending_uploads(:b, :n)"), {"b": before, "n": limit}
        ).all()
    return [(row.firm_id, row.upload_id) for row in rows]


def test_stale_pending_uploads_returns_only_old_pending_uploads_across_firms() -> None:
    firm_a, firm_b = make_firm(), make_firm()
    old = CUTOFF - timedelta(minutes=1)
    stale_a = make_upload(firm_a, _request(firm_a), created_at=old)
    stale_b = make_upload(firm_b, _request(firm_b), created_at=old)
    make_upload(firm_a, _request(firm_a), created_at=CUTOFF)  # not older than the cutoff
    make_upload(firm_a, _request(firm_a), created_at=old, status="scanning")
    make_upload(firm_a, _request(firm_a), created_at=old, status="abandoned")

    stale = {row for row in _stale(CUTOFF) if row[0] in (firm_a, firm_b)}

    assert stale == {(firm_a, stale_a), (firm_b, stale_b)}


def test_stale_pending_uploads_includes_deleted_firms() -> None:
    """Unlike the resolve functions: a deleted firm's stray objects must still be cleaned."""
    firm = make_firm()
    upload = make_upload(firm, _request(firm), created_at=CUTOFF - timedelta(hours=1))
    _set_firm(firm, "deleted_at = now()")

    assert (firm, upload) in _stale(CUTOFF)


@pytest.mark.parametrize("limit", [None, -1, 0])
def test_stale_pending_uploads_returns_nothing_without_a_positive_limit(limit: int | None) -> None:
    firm = make_firm()
    make_upload(firm, _request(firm), created_at=CUTOFF - timedelta(hours=1))

    with system_session() as db:
        rows = db.execute(
            text("SELECT * FROM stale_pending_uploads(:b, :n)"), {"b": CUTOFF, "n": limit}
        ).all()

    assert rows == []


def test_stale_pending_uploads_returns_at_most_the_limit_oldest_first() -> None:
    firm = make_firm()
    request = _request(firm)
    oldest = make_upload(firm, request, created_at=datetime(1991, 1, 1, tzinfo=UTC))
    second = make_upload(firm, request, created_at=datetime(1991, 2, 1, tzinfo=UTC))
    make_upload(firm, request, created_at=datetime(1991, 3, 1, tzinfo=UTC))

    assert _stale(CUTOFF, limit=2) == [(firm, oldest), (firm, second)]


# --- stuck_scanning_uploads(p_after, p_before, p_limit) (migration 0008) -----------------------

AFTER = CUTOFF - timedelta(days=1)


def _stuck(limit: int | None = 100_000) -> list[tuple[UUID, UUID]]:
    with system_session() as db:
        rows = db.execute(
            text("SELECT * FROM stuck_scanning_uploads(:a, :b, :n)"),
            {"a": AFTER, "b": CUTOFF, "n": limit},
        ).all()
    return [(row.firm_id, row.upload_id) for row in rows]


def _scanning(firm: UUID, completed: datetime, **values: Any) -> UUID:
    fields = {"status": "scanning", "created_at": completed, "completed_at": completed}
    return make_upload(firm, _request(firm), **(fields | values))


def test_stuck_scanning_uploads_returns_scans_completed_inside_the_window_across_firms() -> None:
    firm_a, firm_b = make_firm(), make_firm()
    inside = CUTOFF - timedelta(hours=1)
    stuck_a, stuck_b = _scanning(firm_a, inside), _scanning(firm_b, inside)
    _scanning(firm_a, CUTOFF)  # both window ends are open
    _scanning(firm_a, AFTER)
    _scanning(firm_a, AFTER - timedelta(minutes=1))  # given up on
    _scanning(firm_a, inside, status="clean")
    deleted_firm = make_firm()
    stuck_deleted = _scanning(deleted_firm, inside)
    _set_firm(deleted_firm, "deleted_at = now()")  # the scan task skips it, not the function

    stuck = {row for row in _stuck() if row[0] in (firm_a, firm_b, deleted_firm)}

    assert stuck == {(firm_a, stuck_a), (firm_b, stuck_b), (deleted_firm, stuck_deleted)}


@pytest.mark.parametrize("limit", [None, -1, 0])
def test_stuck_scanning_uploads_returns_nothing_without_a_positive_limit(limit: int | None) -> None:
    _scanning(make_firm(), CUTOFF - timedelta(hours=1))

    assert _stuck(limit) == []


def test_stuck_scanning_uploads_returns_at_most_the_limit_oldest_first() -> None:
    firm = make_firm()
    oldest = _scanning(firm, AFTER + timedelta(minutes=1))
    second = _scanning(firm, AFTER + timedelta(minutes=2))
    _scanning(firm, AFTER + timedelta(minutes=3))

    assert _stuck(limit=2) == [(firm, oldest), (firm, second)]


# --- archived clients (security review M1) -------------------------------------------------------


def _archive_client_of(firm: UUID, request: UUID) -> None:
    with tenant_session(firm) as db:
        db.execute(
            text(
                "UPDATE clients SET archived_at = now()"
                " WHERE id = (SELECT client_id FROM document_requests WHERE id = :r)"
            ),
            {"r": request},
        )


def test_an_archived_clients_link_and_sessions_stop_working() -> None:
    firm = make_firm()
    request = _request(firm, status="complete")
    link_hash = new_token_hash()
    link = make_portal_link(firm, request, token_hash=link_hash)
    client_session = make_portal_session(firm, request, link_id=link)
    preview = make_portal_session(firm, request, created_by_staff=make_staff(firm))
    assert len(_resolve_token(link_hash)) == 1

    _archive_client_of(firm, request)

    assert _resolve_token(link_hash) == []
    assert _resolve_session(client_session) == []
    assert _resolve_session(preview) == []


# --- absolute session lifetime (security review M3) ---------------------------------------------

CREATED = datetime(2026, 3, 1, 9, tzinfo=UTC)


@pytest.mark.parametrize(("preview", "cap"), [(False, 12), (True, 2)], ids=["client", "preview"])
def test_a_session_cannot_outlive_its_absolute_cap(preview: bool, cap: int) -> None:
    firm = make_firm()
    request = _request(firm)
    at_cap = CREATED + timedelta(hours=cap)

    def session(expires_at: datetime) -> bytes:
        owner = (
            {"created_by_staff": make_staff(firm)}
            if preview
            else {"link_id": make_portal_link(firm, request, revoked_at=datetime.now(UTC))}
        )
        return make_portal_session(
            firm, request, created_at=CREATED, expires_at=expires_at, **owner
        )

    session(at_cap)
    with pytest.raises(IntegrityError, match="ck_portal_sessions_max_lifetime"):
        session(at_cap + timedelta(seconds=1))


# --- upload provenance (security review M4) ------------------------------------------------------


def test_a_client_upload_records_its_link() -> None:
    firm = make_firm()
    request = _request(firm)
    link = make_portal_link(firm, request)
    upload = make_upload(firm, request, link_id=link)

    assert (
        _count(
            firm, "SELECT count(*) FROM uploads WHERE id = :u AND link_id = :l", u=upload, l=link
        )
        == 1
    )


@pytest.mark.parametrize("kind", ["staff", "seed"])
def test_only_client_uploads_name_a_link(kind: str) -> None:
    firm = make_firm()
    request = _request(firm)
    staff = {"uploaded_by_user": make_staff(firm)} if kind == "staff" else {}

    with pytest.raises(IntegrityError, match="ck_uploads_link_client_only"):
        make_upload(
            firm,
            request,
            uploaded_by_kind=kind,
            link_id=make_portal_link(firm, request),
            **staff,
        )


def test_an_upload_cannot_name_a_link_of_another_request_or_firm() -> None:
    firm, other_firm = make_firm(), make_firm()
    request = _request(firm)
    same_firm_link = make_portal_link(firm, _request(firm))
    other_request = _request(other_firm)
    other_firm_link = make_portal_link(other_firm, other_request)

    for link in (same_firm_link, other_firm_link):
        with pytest.raises(IntegrityError, match="fk_uploads_firm_id_portal_links"):
            make_upload(firm, request, link_id=link)


def test_deleting_a_link_keeps_its_uploads_without_the_link() -> None:
    firm = make_firm()
    request = _request(firm)
    link = make_portal_link(firm, request)
    upload = make_upload(firm, request, link_id=link)

    with tenant_session(firm) as db:
        db.execute(text("DELETE FROM portal_links WHERE id = :l"), {"l": link})
        row = db.execute(
            text("SELECT firm_id, request_id, link_id FROM uploads WHERE id = :u"), {"u": upload}
        ).one()

    assert tuple(row) == (firm, request, None)


def test_deleting_a_request_with_link_uploads_deletes_everything() -> None:
    """The links' SET NULL (link_id) and the uploads' own cascade run in one statement."""
    firm = make_firm()
    request = _request(firm)
    link = make_portal_link(firm, request)
    make_upload(firm, request, make_request_item(firm, request), link_id=link)

    with tenant_session(firm) as db:
        db.execute(text("DELETE FROM document_requests WHERE id = :r"), {"r": request})

    for table in TABLES:
        assert _count(firm, f"SELECT count(*) FROM {table}") == 0, table  # noqa: S608
