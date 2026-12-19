"""The malware scan of completed uploads and the hourly upload cleanup (T4.6, architecture.md
§7-§8, D-36): real database (app role, RLS), fake storage and fake scanner."""

import io
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from pypdf import PdfWriter
from sqlalchemy import Connection, delete, select, update
from structlog.testing import capture_logs

from app.core.db import tenant_session
from app.integrations.scanner import get_scanner
from app.integrations.scanner.base import ScannerError
from app.integrations.scanner.fake import EICAR, FakeScanner
from app.integrations.storage import get_storage
from app.integrations.storage.base import StorageError, staging_key
from app.integrations.storage.fake import FakeStorage
from app.modules.audit.models import AuditEvent
from app.modules.firms.models import Firm
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.uploads import maintenance, scanning
from app.modules.uploads.models import Upload, object_key
from app.workers.tasks import uploads as upload_tasks
from tests.factories import (
    make_client,
    make_firm,
    make_request,
    make_request_item,
    make_staff,
    make_upload,
)

USED = 10_000  # the firm's storage before the scan; the upload is counted in it
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40


def _pdf(pages: int = 2, password: str | None = None) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    if password is not None:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@dataclass(frozen=True)
class Scan:
    storage: FakeStorage
    scanner: FakeScanner
    firm_id: UUID
    request_id: UUID
    item_id: UUID

    def upload(self, data: bytes, **values: Any) -> UUID:
        """A completed upload (`scanning`, counted) whose final object holds `data`."""
        fields = {"status": "scanning", "size_bytes": len(data), "completed_at": datetime.now(UTC)}
        upload_id = make_upload(self.firm_id, self.request_id, self.item_id, **(fields | values))
        self.storage.put(object_key(self.firm_id, self.request_id, upload_id), data, "x/y")
        return upload_id

    def key(self, upload_id: UUID) -> str:
        return object_key(self.firm_id, self.request_id, upload_id)


@pytest.fixture
def env(db: Connection) -> Scan:
    storage, scanner = get_storage(), get_scanner()
    assert isinstance(storage, FakeStorage)
    assert isinstance(scanner, FakeScanner)
    storage.objects.clear()
    scanner.scanned.clear()
    firm_id = make_firm()
    staff_id = make_staff(firm_id)
    request_id = make_request(
        firm_id, make_client(firm_id), staff_id, status="sent", sent_at=datetime.now(UTC)
    )
    item_id = make_request_item(firm_id, request_id, 0)
    _set(firm_id, Firm, storage_bytes_used=USED)
    return Scan(storage, scanner, firm_id, request_id, item_id)


def _set(firm_id: UUID, model: Any, **values: Any) -> None:
    with tenant_session(firm_id) as db:
        db.execute(update(model).values(**values))


def _get(firm_id: UUID, model: Any, row_id: UUID) -> Any:
    with tenant_session(firm_id) as db:
        return db.execute(select(model).where(model.id == row_id)).scalar_one()


def _used(firm_id: UUID) -> int:
    with tenant_session(firm_id) as db:
        return db.execute(select(Firm.storage_bytes_used)).scalar_one()


def _audit(firm_id: UUID) -> list[tuple[str, dict[str, Any]]]:
    with tenant_session(firm_id) as db:
        events = db.scalars(select(AuditEvent).order_by(AuditEvent.id))
        return [(event.action, event.metadata_) for event in events]


# --- uploads.scan -------------------------------------------------------------------------------


def test_a_clean_pdf_is_kept_and_its_item_received(env: Scan) -> None:
    upload_id = env.upload(_pdf(pages=3))

    assert scanning.scan(env.firm_id, upload_id) == "clean"

    upload = _get(env.firm_id, Upload, upload_id)
    assert (upload.status, upload.scan_result, upload.detected_content_type) == (
        "clean",
        "OK",
        "application/pdf",
    )
    assert (upload.page_count, upload.scanned_at is not None) == (3, True)
    assert env.key(upload_id) in env.storage.objects
    assert _get(env.firm_id, RequestItem, env.item_id).status == "received"
    assert _get(env.firm_id, DocumentRequest, env.request_id).status == "in_progress"
    assert _used(env.firm_id) == USED
    assert _audit(env.firm_id) == [("upload.scanned", {"result": "clean"})]


def test_a_clean_photo_for_a_rejected_item_makes_it_received_again(env: Scan) -> None:
    _set(env.firm_id, RequestItem, status="rejected", status_note="Too blurry")
    upload_id = env.upload(PNG, declared_content_type="image/png")

    scanning.scan(env.firm_id, upload_id)

    item = _get(env.firm_id, RequestItem, env.item_id)
    # The note stays: deleting this file must bring the rejection back (T5.7).
    assert (item.status, item.status_note) == ("received", "Too blurry")
    assert _get(env.firm_id, Upload, upload_id).page_count is None


def test_an_infected_file_is_deleted_and_uncounted(env: Scan) -> None:
    upload_id = env.upload(b"%PDF-1.7 " + EICAR)

    assert scanning.scan(env.firm_id, upload_id) == "infected"

    upload = _get(env.firm_id, Upload, upload_id)
    assert (upload.status, upload.scan_result) == ("infected", "FOUND Eicar-Test-Signature")
    assert env.storage.objects == {}
    assert _used(env.firm_id) == USED - upload.size_bytes
    assert _get(env.firm_id, RequestItem, env.item_id).status == "missing"
    assert _audit(env.firm_id) == [("upload.scanned", {"result": "infected"})]


@pytest.mark.parametrize(
    ("data", "declared", "detected"),
    [
        (PNG, "application/pdf", "image/png"),  # renamed photo
        (b"<html><script>alert(1)</script>", "application/pdf", None),  # nothing it claims
        (b"%PDF-1.7 not an image", "image/jpeg", "application/pdf"),
    ],
)
def test_a_file_whose_bytes_are_another_type_is_rejected(
    env: Scan, data: bytes, declared: str, detected: str | None
) -> None:
    upload_id = env.upload(data, declared_content_type=declared)

    assert scanning.scan(env.firm_id, upload_id) == "rejected_type"

    upload = _get(env.firm_id, Upload, upload_id)
    assert (upload.status, upload.scan_result, upload.detected_content_type) == (
        "rejected_type",
        "type_mismatch",
        detected,
    )
    assert env.storage.objects == {}
    assert _used(env.firm_id) == USED - len(data)


def test_an_encrypted_or_broken_pdf_is_clean_without_a_page_count(env: Scan) -> None:
    for data in (
        _pdf(password="test-only"),  # noqa: S106 - a test PDF, not a credential
        b"%PDF-1.7 garbage that pypdf cannot read",
    ):
        upload_id = env.upload(data)

        assert scanning.scan(env.firm_id, upload_id) == "clean"
        assert _get(env.firm_id, Upload, upload_id).page_count is None  # P6 reports it


def test_only_a_scanning_upload_is_scanned(env: Scan) -> None:
    upload_id = env.upload(_pdf(), status="clean")

    assert scanning.scan(env.firm_id, upload_id) == "skipped"
    assert env.scanner.scanned == []


def test_a_lost_object_is_rejected_and_uncounted(env: Scan) -> None:
    upload_id = env.upload(_pdf())
    env.storage.objects.clear()

    assert scanning.scan(env.firm_id, upload_id) == "rejected_type"
    assert _get(env.firm_id, Upload, upload_id).scan_result == "missing"
    assert _used(env.firm_id) == USED - _get(env.firm_id, Upload, upload_id).size_bytes


@pytest.mark.parametrize("data", [_pdf(), b"%PDF-1.7 " + EICAR], ids=["clean", "infected"])
def test_a_file_deleted_during_its_scan_stays_deleted(
    env: Scan, monkeypatch: pytest.MonkeyPatch, data: bytes
) -> None:
    upload_id = env.upload(data)
    scan = env.scanner.scan

    def scan_while_deleted(chunks: Any) -> Any:
        verdict = scan(chunks)
        _set(env.firm_id, Upload, status="deleted", deleted_at=datetime.now(UTC))
        return verdict

    monkeypatch.setattr(env.scanner, "scan", scan_while_deleted)

    scanning.scan(env.firm_id, upload_id)

    assert _get(env.firm_id, Upload, upload_id).status == "deleted"
    assert _used(env.firm_id) == USED  # the client's delete takes its size off, not the scan
    assert _get(env.firm_id, RequestItem, env.item_id).status == "missing"
    assert _audit(env.firm_id) == []


@pytest.mark.parametrize(
    ("item_status", "request_status"),
    [("accepted", "sent"), ("missing", "complete")],
    ids=["item", "request"],
)
def test_a_closed_item_or_request_is_left_as_it_is(
    env: Scan, item_status: str, request_status: str
) -> None:
    _set(env.firm_id, RequestItem, status=item_status)
    _set(env.firm_id, DocumentRequest, status=request_status)
    upload_id = env.upload(_pdf())

    assert scanning.scan(env.firm_id, upload_id) == "clean"
    assert _get(env.firm_id, RequestItem, env.item_id).status == item_status
    assert _get(env.firm_id, DocumentRequest, env.request_id).status == request_status


def test_no_verdict_leaves_the_upload_scanning_for_a_retry(
    env: Scan, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload_id = env.upload(_pdf())

    def down(_chunks: Any) -> Any:
        raise ScannerError("clamd unreachable")

    monkeypatch.setattr(env.scanner, "scan", down)

    with pytest.raises(ScannerError):
        scanning.scan(env.firm_id, upload_id)
    assert _get(env.firm_id, Upload, upload_id).status == "scanning"
    assert env.key(upload_id) in env.storage.objects


def test_a_failed_delete_keeps_the_verdict_and_the_retry_deletes(
    env: Scan, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload_id = env.upload(b"%PDF-1.7 " + EICAR)
    delete = env.storage.delete

    def down(_key: str) -> None:
        raise StorageError("delete failed")

    monkeypatch.setattr(env.storage, "delete", down)

    with pytest.raises(StorageError):  # the task's autoretry runs the scan again
        scanning.scan(env.firm_id, upload_id)
    assert _get(env.firm_id, Upload, upload_id).status == "infected"  # the verdict stays
    assert _used(env.firm_id) == USED - _get(env.firm_id, Upload, upload_id).size_bytes

    monkeypatch.setattr(env.storage, "delete", delete)
    assert scanning.scan(env.firm_id, upload_id) == "skipped"
    assert env.storage.objects == {}
    assert _used(env.firm_id) == USED - _get(env.firm_id, Upload, upload_id).size_bytes  # once
    assert [action for action, _ in _audit(env.firm_id)] == ["upload.scanned"]


def test_a_request_purged_during_the_scan_is_skipped(
    env: Scan, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload_id = env.upload(_pdf())
    scan = env.scanner.scan

    def scan_while_purged(chunks: Any) -> Any:
        verdict = scan(chunks)
        with tenant_session(env.firm_id) as db:
            db.execute(delete(DocumentRequest))  # cascades to its items and uploads
        return verdict

    monkeypatch.setattr(env.scanner, "scan", scan_while_purged)

    assert scanning.scan(env.firm_id, upload_id) == "clean"  # nothing left to record
    assert _audit(env.firm_id) == []


def test_the_task_takes_ids_as_strings(env: Scan) -> None:
    upload_id = env.upload(_pdf())

    upload_tasks.scan.run(str(env.firm_id), str(upload_id))

    assert _get(env.firm_id, Upload, upload_id).status == "clean"


# --- uploads.expire_pending ---------------------------------------------------------------------


def test_an_hour_old_pending_upload_is_abandoned_with_its_objects(env: Scan) -> None:
    now = datetime.now(UTC)
    old = make_upload(env.firm_id, env.request_id, env.item_id, created_at=now - timedelta(hours=2))
    claimed = make_upload(
        env.firm_id,
        env.request_id,
        env.item_id,
        created_at=now - timedelta(hours=2),
        completed_at=now - timedelta(hours=1),  # a `/complete` that crashed after its claim
    )
    fresh = make_upload(env.firm_id, env.request_id, env.item_id)
    for upload_id in (old, claimed):
        env.storage.put(env.key(upload_id), b"x", modified=now)
        env.storage.put(staging_key(env.key(upload_id)), b"x", modified=now)

    done = maintenance.expire_pending(now)

    assert done.abandoned == 2
    assert _get(env.firm_id, Upload, old).status == "abandoned"
    assert _get(env.firm_id, Upload, claimed).status == "abandoned"
    assert _get(env.firm_id, Upload, fresh).status == "pending_upload"
    assert env.storage.objects == {}
    assert _used(env.firm_id) == USED  # pending uploads were never counted


def test_a_lost_scan_is_queued_again_within_a_day(
    env: Scan, monkeypatch: pytest.MonkeyPatch
) -> None:
    queued: list[tuple[UUID, UUID]] = []
    monkeypatch.setattr(upload_tasks, "enqueue_scan", lambda f, u: queued.append((f, u)) or True)
    now = datetime.now(UTC)

    def scanning_since(ago: timedelta) -> UUID:
        return env.upload(_pdf(), created_at=now - ago, completed_at=now - ago)

    stuck = scanning_since(timedelta(hours=1))
    scanning_since(timedelta(minutes=5))  # its scan is probably running
    scanning_since(timedelta(days=2))  # given up on: stays `scanning`, never downloadable

    done = maintenance.expire_pending(now)

    assert (done.requeued, queued) == (1, [(env.firm_id, stuck)])


def test_a_broker_outage_stops_the_requeue_until_the_next_run(
    env: Scan, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(upload_tasks, "enqueue_scan", lambda *_args: False)
    now = datetime.now(UTC)
    for _ in range(2):
        env.upload(
            _pdf(), created_at=now - timedelta(hours=1), completed_at=now - timedelta(hours=1)
        )

    assert maintenance.expire_pending(now).requeued == 0


def test_old_staging_objects_go_whatever_their_upload_says(env: Scan) -> None:
    now = datetime.now(UTC)
    late_reput = env.upload(_pdf(), status="clean")
    env.storage.put(staging_key(env.key(late_reput)), b"x", modified=now - timedelta(minutes=20))
    in_flight = make_upload(env.firm_id, env.request_id, env.item_id)
    env.storage.put(staging_key(env.key(in_flight)), b"x", modified=now - timedelta(minutes=2))

    done = maintenance.expire_pending(now)

    assert done.staging_deleted == 1
    assert set(env.storage.objects) == {env.key(late_reput), staging_key(env.key(in_flight))}


def test_a_failed_staging_sweep_does_not_stop_the_rest(
    env: Scan, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(_before: datetime) -> int:
        raise StorageError("list failed")

    monkeypatch.setattr(env.storage, "delete_stale_staging", down)
    now = datetime.now(UTC)
    old = make_upload(env.firm_id, env.request_id, env.item_id, created_at=now - timedelta(hours=2))

    done = maintenance.expire_pending(now)

    assert (done.abandoned, done.staging_deleted) == (1, 0)
    assert _get(env.firm_id, Upload, old).status == "abandoned"


# --- removing the objects of uploads that are gone ----------------------------------------------


def _gone(env: Scan, status: str, *, age: timedelta = timedelta(hours=2), **values: Any) -> UUID:
    """A removed upload whose objects are still in the store."""
    now = datetime.now(UTC)
    if status == "deleted":
        values.setdefault("deleted_at", now - age)
    upload_id = make_upload(
        env.firm_id,
        env.request_id,
        env.item_id,
        status=status,
        created_at=now - age,
        **values,
    )
    env.storage.put(env.key(upload_id), b"x", modified=now)
    env.storage.put(staging_key(env.key(upload_id)), b"x", modified=now)
    return upload_id


@pytest.mark.parametrize("status", ["deleted", "infected", "rejected_type", "abandoned"])
def test_a_removed_uploads_objects_are_deleted_and_stamped(env: Scan, status: str) -> None:
    upload_id = _gone(env, status)
    now = datetime.now(UTC)

    done = maintenance.expire_pending(now)

    assert done.objects_removed == 1
    assert env.storage.objects == {}
    assert _get(env.firm_id, Upload, upload_id).object_deleted_at == now
    assert maintenance.expire_pending(now).objects_removed == 0  # once is enough


def test_a_live_or_just_touched_upload_keeps_its_objects(env: Scan) -> None:
    now = datetime.now(UTC)
    kept = [
        _gone(env, "clean"),
        _gone(env, "deleted", age=timedelta(minutes=5)),  # too new
        _gone(env, "abandoned", completed_at=now - timedelta(minutes=5)),  # a copy may be running
    ]

    done = maintenance.expire_pending(now)

    assert done.objects_removed == 0
    for upload_id in kept:
        assert env.key(upload_id) in env.storage.objects
        assert _get(env.firm_id, Upload, upload_id).object_deleted_at is None


def test_a_delete_that_fails_is_retried_on_the_next_run(
    env: Scan, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload_id = _gone(env, "infected")

    def down(_key: str) -> None:
        raise StorageError("delete failed")

    with monkeypatch.context() as patch, capture_logs() as logs:
        patch.setattr(env.storage, "delete", down)
        assert maintenance.expire_pending(datetime.now(UTC)).objects_removed == 0

    assert _get(env.firm_id, Upload, upload_id).object_deleted_at is None
    failed = [entry for entry in logs if entry["event"] == "upload_object_delete_failed"]
    assert {entry["upload_id"] for entry in failed} == {str(upload_id)}
    assert env.key(upload_id) not in str(logs)  # ids only, never keys

    assert maintenance.expire_pending(datetime.now(UTC)).objects_removed == 1
    assert env.storage.objects == {}


def test_a_store_that_is_down_is_given_up_on_until_the_next_run(
    env: Scan, monkeypatch: pytest.MonkeyPatch
) -> None:
    for _ in range(maintenance.MAX_FAILURES_IN_A_ROW + 3):
        _gone(env, "deleted")
    calls: list[str] = []

    def down(key: str) -> None:
        calls.append(key)
        raise StorageError("delete failed")

    monkeypatch.setattr(env.storage, "delete", down)

    assert maintenance.expire_pending(datetime.now(UTC)).objects_removed == 0
    assert len(calls) == 2 * maintenance.MAX_FAILURES_IN_A_ROW  # both keys of each row tried


def test_a_run_cut_short_keeps_what_it_already_stamped(
    env: Scan, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The task's time limit can kill a run at any delete."""
    monkeypatch.setattr(maintenance, "STAMP_CHUNK", 2)
    for _ in range(3):
        _gone(env, "deleted")
    delete = env.storage.delete
    calls: list[str] = []

    def killed_on_the_third_row(key: str) -> None:
        calls.append(key)
        if len(calls) > 4:
            raise RuntimeError("time limit")
        delete(key)

    monkeypatch.setattr(env.storage, "delete", killed_on_the_third_row)

    with pytest.raises(RuntimeError):
        maintenance.expire_pending(datetime.now(UTC))

    monkeypatch.setattr(env.storage, "delete", delete)
    assert maintenance.expire_pending(datetime.now(UTC)).objects_removed == 1


def test_no_delete_starts_once_the_time_budget_is_spent(
    env: Scan, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(maintenance, "REMOVAL_TIME_BUDGET", timedelta(0))
    upload_id = _gone(env, "deleted")

    assert maintenance.expire_pending(datetime.now(UTC)).objects_removed == 0
    assert env.key(upload_id) in env.storage.objects
