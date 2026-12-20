"""The AI check of a clean upload (T6.3, ai-validation.md §2): real database (app role, RLS),
fake storage, and the fake validator, which reads the end of the file name."""

import io
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from celery.exceptions import Retry, SoftTimeLimitExceeded, TimeLimitExceeded
from pypdf import PdfReader, PdfWriter
from sqlalchemy import Connection, delete, select, update
from sqlalchemy.exc import OperationalError as DatabaseUnavailableError
from structlog.testing import capture_logs

from app.core.db import tenant_session
from app.core.errors import RateLimitedError
from app.core.plans import DEMO_MAX_AI_CHECKS
from app.integrations.llm.base import (
    DocumentToCheck,
    InvalidOutputError,
    ValidatorRefusedError,
    ValidatorResult,
    ValidatorUnavailableError,
)
from app.integrations.llm.fake import FakeValidator
from app.integrations.storage import get_storage
from app.integrations.storage.base import StorageError
from app.integrations.storage.fake import FakeStorage
from app.modules.classification import queueing, service
from app.modules.classification.models import Classification
from app.modules.classification.prompt import JSON_REMINDER
from app.modules.firms.models import Firm
from app.modules.notifications.models import Notification
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.uploads import scanning
from app.modules.uploads.models import Upload, object_key
from app.workers.tasks import classification as tasks
from tests.factories import (
    make_classification,
    make_client,
    make_firm,
    make_request,
    make_request_item,
    make_staff,
    make_upload,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
Q1 = {"period_start": date(2026, 1, 1), "period_end": date(2026, 3, 31)}


class RecordingValidator(FakeValidator):
    """The fake, remembering what it was sent; `script` replaces its first answers."""

    def __init__(self) -> None:
        super().__init__()
        self.sent: list[DocumentToCheck] = []
        self.script: list[Exception] = []
        self.during: Callable[[], None] = lambda: None

    def validate(self, document: DocumentToCheck) -> ValidatorResult:
        self.sent.append(document)
        self.during()
        if self.script:
            raise self.script.pop(0)
        return super().validate(document)


@dataclass(frozen=True)
class Env:
    storage: FakeStorage
    validator: RecordingValidator
    firm_id: UUID
    request_id: UUID
    item_id: UUID

    def upload(self, filename: str = "statement.png", data: bytes = PNG, **values: Any) -> UUID:
        """A clean upload of the bank statement item, its object in storage."""
        content_type = "application/pdf" if filename.endswith(".pdf") else "image/png"
        fields: dict[str, Any] = {
            "item_id": self.item_id,
            "status": "clean",
            "size_bytes": len(data),
            "original_filename": filename,
            "declared_content_type": content_type,
            "detected_content_type": content_type,
            "completed_at": datetime.now(UTC),
        }
        upload_id = make_upload(self.firm_id, self.request_id, **(fields | values))
        self.storage.put(object_key(self.firm_id, self.request_id, upload_id), data, content_type)
        return upload_id

    def validate(self, upload_id: UUID) -> str:
        return service.validate_upload(self.firm_id, upload_id)


@pytest.fixture
def env(db: Connection, monkeypatch: pytest.MonkeyPatch) -> Env:
    storage = get_storage()
    assert isinstance(storage, FakeStorage)
    storage.objects.clear()
    validator = RecordingValidator()
    monkeypatch.setattr(service, "get_document_validator", lambda: validator)
    firm_id = make_firm(storage_bytes_used=10_000)
    client_id = make_client(firm_id, display_name="Jane Smith", secondary_names=["Smith Ltd"])
    request_id = make_request(
        firm_id, client_id, make_staff(firm_id), status="sent", sent_at=datetime.now(UTC), **Q1
    )
    item_id = make_request_item(firm_id, request_id, 0, expected_doc_type="bank_statement")
    return Env(storage, validator, firm_id, request_id, item_id)


def _set(firm_id: UUID, model: Any, **values: Any) -> None:
    with tenant_session(firm_id) as db:
        db.execute(update(model).values(**values))


def _rows(firm_id: UUID, model: Any = Classification) -> list[Any]:
    with tenant_session(firm_id) as db:
        return list(db.scalars(select(model).order_by(model.created_at, model.id)))


def _item_status(env: Env) -> str:
    with tenant_session(env.firm_id) as db:
        return db.execute(select(RequestItem.status)).scalar_one()


def _make_demo(env: Env, **values: Any) -> None:
    _set(
        env.firm_id,
        Firm,
        is_demo=True,
        demo_expires_at=datetime.now(UTC) + timedelta(hours=1),
        **values,
    )


def _only(firm_id: UUID) -> Classification:
    [row] = _rows(firm_id)
    assert isinstance(row, Classification)
    return row


# --- the result -------------------------------------------------------------------------------


def test_the_expected_document_is_verified_and_stored(env: Env) -> None:
    upload_id = env.upload()

    assert env.validate(upload_id) == "verified"

    row = _only(env.firm_id)
    assert (row.upload_id, row.provider, row.model, row.prompt_version) == (
        upload_id,
        "fake",
        "fake-1",
        "v1",
    )
    assert (row.expected_doc_type, row.doc_type) == ("bank_statement", "bank_statement")
    assert (row.period_start, row.period_end) == (Q1["period_start"], Q1["period_end"])
    assert (row.decision, row.reason_codes) == ("verified", [])
    assert (row.confidence, row.is_legible, row.name_match_score) == (Decimal("0.97"), True, None)
    assert row.input_tokens is not None
    # The check never touches the item: staff accept (security.md §7).
    assert _item_status(env) == "missing"
    assert _rows(env.firm_id, Notification) == []


@pytest.mark.parametrize(
    ("ending", "decision", "codes", "kind"),
    [
        ("-wrongtype", "mismatch", ["wrong_type"], "upload_mismatch"),
        ("-wrongperiod", "mismatch", ["wrong_period"], "upload_mismatch"),
        ("-wrongname", "mismatch", ["name_mismatch"], "upload_mismatch"),
        ("-blurry", "unreadable", ["unreadable"], "upload_unreadable"),
        ("-lowconfidence", "needs_review", ["low_confidence"], None),
        # The model obeyed text in the document: the file still cannot pass.
        ("-inject", "mismatch", ["wrong_type"], "upload_mismatch"),
    ],
)
def test_each_problem_has_its_decision_and_staff_hear_of_it(
    env: Env, ending: str, decision: str, codes: list[str], kind: str | None
) -> None:
    upload_id = env.upload(f"file{ending}.png")

    assert env.validate(upload_id) == decision

    row = _only(env.firm_id)
    assert (row.decision, row.reason_codes) == (decision, codes)
    notes = _rows(env.firm_id, Notification)
    assert [note.kind for note in notes] == ([kind] if kind else [])
    assert all(note.payload["upload_id"] == str(upload_id) for note in notes)


def test_what_the_model_wrote_is_neither_stored_nor_logged(env: Env) -> None:
    with capture_logs() as logs:
        env.validate(env.upload("file-wrongname.png"))

    row = _only(env.firm_id)
    stored = [getattr(row, column.key) for column in Classification.__table__.columns]
    note = _rows(env.firm_id, Notification)[0]
    assert row.reasons is None
    for text in (str(stored), str(logs), note.title, str(note.payload)):
        assert "Quillfeather" not in text
        assert "Fake check" not in text
    assert "file-wrongname" not in str(logs)


def test_the_client_name_is_compared_here_and_never_sent(env: Env) -> None:
    env.validate(env.upload())

    [sent] = env.validator.sent
    assert "Smith" not in sent.system_prompt + sent.user_prompt


def test_nobody_is_told_about_a_closed_request(env: Env) -> None:
    _set(env.firm_id, DocumentRequest, status="complete", completed_at=datetime.now(UTC))

    assert env.validate(env.upload("file-wrongtype.png")) == "mismatch"
    assert _rows(env.firm_id, Notification) == []


def test_the_firm_threshold_decides(env: Env) -> None:
    _set(env.firm_id, Firm, ai_confidence_threshold=Decimal("0.50"))

    assert env.validate(env.upload("file-lowconfidence.png")) == "verified"


def test_a_file_under_no_item_is_checked_without_a_type(env: Env) -> None:
    assert env.validate(env.upload("file-wrongtype.png", item_id=None)) == "verified"
    assert _only(env.firm_id).expected_doc_type is None


# --- what is checked --------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["pending_upload", "scanning", "infected", "deleted"])
def test_only_clean_files_are_sent(env: Env, status: str) -> None:
    deleted_at = datetime.now(UTC) if status == "deleted" else None

    assert env.validate(env.upload(status=status, deleted_at=deleted_at)) == "skipped"
    assert env.validator.sent == []


def test_a_firm_with_ai_off_sends_nothing(env: Env) -> None:
    _set(env.firm_id, Firm, ai_enabled=False)

    assert env.validate(env.upload()) == "skipped"
    assert env.validator.sent == []


@pytest.mark.parametrize(
    ("model", "values"),
    [
        (Firm, {"deleted_at": datetime(2026, 1, 1, tzinfo=UTC)}),
        (Firm, {"is_demo": True, "demo_expires_at": datetime(2026, 1, 1, tzinfo=UTC)}),
        (DocumentRequest, {"status": "cancelled"}),
    ],
)
def test_nothing_is_sent_once_the_firm_or_request_ended(
    env: Env, model: Any, values: dict[str, Any]
) -> None:
    upload_id = env.upload()
    _set(env.firm_id, model, **values)

    assert env.validate(upload_id) == "skipped"
    assert env.validator.sent == []


def test_a_broken_pdf_is_left_to_staff(env: Env) -> None:
    assert env.validate(env.upload("statement.pdf", b"%PDF-1.7 broken")) == "error"
    assert _only(env.firm_id).reason_codes == ["check_failed"]
    assert env.validator.sent == []


def test_another_firms_upload_is_not_found(env: Env) -> None:
    upload_id = env.upload()

    assert service.validate_upload(make_firm(), upload_id) == "skipped"
    assert service.validate_upload(env.firm_id, uuid4()) == "skipped"
    assert env.validator.sent == []


def test_a_second_run_does_nothing(env: Env) -> None:
    upload_id = env.upload()
    env.validate(upload_id)

    assert env.validate(upload_id) == "skipped"
    assert len(env.validator.sent) == len(_rows(env.firm_id)) == 1


def test_a_result_staff_want_replaced_is_replaced_once(env: Env) -> None:
    upload_id = env.upload()
    env.validate(upload_id)
    old = _only(env.firm_id)
    with tenant_session(env.firm_id) as db:  # the test's transaction has one `now()`
        db.execute(update(Classification).values(created_at=old.created_at - timedelta(hours=1)))

    assert service.validate_upload(env.firm_id, upload_id, old.id) == "verified"
    # Asked twice, or delivered twice: the newest result is no longer the one to replace.
    assert service.validate_upload(env.firm_id, upload_id, old.id) == "skipped"
    assert len(_rows(env.firm_id)) == 2


def test_a_file_moved_to_another_type_is_checked_again(env: Env) -> None:
    upload_id = env.upload()
    env.validate(upload_id)
    payslips = make_request_item(env.firm_id, env.request_id, 1, expected_doc_type="payslip")
    _set(env.firm_id, Upload, item_id=payslips)

    assert env.validate(upload_id) == "verified"
    assert {row.expected_doc_type for row in _rows(env.firm_id)} == {"bank_statement", "payslip"}


def test_a_file_already_gone_from_storage_is_skipped(env: Env) -> None:
    upload_id = env.upload()
    env.storage.objects.clear()

    assert env.validate(upload_id) == "skipped"
    assert _rows(env.firm_id) == []


def test_a_password_protected_pdf_costs_no_call(env: Env) -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("secret")
    out = io.BytesIO()
    writer.write(out)
    _make_demo(env)

    assert env.validate(env.upload("statement.pdf", out.getvalue())) == "unreadable"
    row = _only(env.firm_id)
    assert (row.reason_codes, row.model) == (["password_protected"], "fake-1")
    assert (env.validator.sent, _rows(env.firm_id, Firm)[0].demo_ai_used) == ([], 0)


def test_a_long_pdf_is_cut(env: Env) -> None:
    writer = PdfWriter()
    for _ in range(40):
        writer.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    writer.write(out)

    env.validate(env.upload("statement.pdf", out.getvalue(), page_count=1))

    assert len(PdfReader(io.BytesIO(env.validator.sent[0].data)).pages) == 30


# --- what happens meanwhile -------------------------------------------------------------------


def test_a_file_deleted_during_the_check_gets_no_result(env: Env) -> None:
    upload_id = env.upload()
    env.validator.during = lambda: _set(
        env.firm_id, Upload, status="deleted", deleted_at=datetime.now(UTC)
    )

    assert env.validate(upload_id) == "skipped"
    assert _rows(env.firm_id) == []


def test_a_file_moved_during_the_check_gets_no_result_for_the_old_type(env: Env) -> None:
    payslips = make_request_item(env.firm_id, env.request_id, 1, expected_doc_type="payslip")
    env.validator.during = lambda: _set(env.firm_id, Upload, item_id=payslips)

    assert env.validate(env.upload("file-wrongtype.png")) == "skipped"
    assert (_rows(env.firm_id), _rows(env.firm_id, Notification)) == ([], [])


def test_two_runs_at_once_store_one_result(env: Env) -> None:
    upload_id = env.upload()
    env.validator.during = lambda: None if _rows(env.firm_id) else _other_run(env, upload_id)

    assert env.validate(upload_id) == "skipped"
    assert len(_rows(env.firm_id)) == 1


def _other_run(env: Env, upload_id: UUID) -> None:
    make_classification(env.firm_id, upload_id)


def test_a_request_purged_during_the_check_is_skipped(env: Env) -> None:
    def _purge() -> None:
        with tenant_session(env.firm_id) as db:
            db.execute(delete(DocumentRequest))

    env.validator.during = _purge

    assert env.validate(env.upload()) == "skipped"


# --- when the model gives no answer -------------------------------------------------------------


def test_one_unusable_answer_is_asked_again_for_json(env: Env) -> None:
    env.validator.script = [InvalidOutputError("not JSON", input_tokens=100, output_tokens=7)]

    assert env.validate(env.upload()) == "verified"

    first, second = env.validator.sent
    assert JSON_REMINDER not in first.system_prompt
    assert JSON_REMINDER in second.system_prompt
    assert replace(second, system_prompt=first.system_prompt) == first


def test_two_unusable_answers_go_to_staff(env: Env) -> None:
    env.validator.script = [
        InvalidOutputError("not JSON", input_tokens=100, output_tokens=7),
        InvalidOutputError("doc_type", input_tokens=110, output_tokens=9),
    ]

    assert env.validate(env.upload()) == "needs_review"

    row = _only(env.firm_id)
    assert (len(env.validator.sent), row.reason_codes, row.doc_type) == (
        2,
        ["invalid_output"],
        None,
    )
    assert (row.input_tokens, row.output_tokens) == (210, 16)  # both calls are counted


def test_a_refused_call_is_an_error_at_once(env: Env) -> None:
    env.validator.script = [ValidatorRefusedError("gemini 400")]

    assert env.validate(env.upload()) == "error"
    assert _only(env.firm_id).reason_codes == ["provider_refused"]


def test_the_demo_allowance_is_counted_and_ends(env: Env) -> None:
    _make_demo(env, demo_ai_used=DEMO_MAX_AI_CHECKS - 1)

    assert env.validate(env.upload()) == "verified"
    assert env.validate(env.upload()) == "error"

    assert sorted(row.reason_codes for row in _rows(env.firm_id)) == [[], ["demo_quota"]]
    assert _rows(env.firm_id, Firm)[0].demo_ai_used == DEMO_MAX_AI_CHECKS
    assert len(env.validator.sent) == 1


@pytest.mark.parametrize(
    "error", [ValidatorUnavailableError("gemini 429"), SoftTimeLimitExceeded(), RuntimeError()]
)
def test_a_failed_call_gives_the_demo_check_back(env: Env, error: Exception) -> None:
    _make_demo(env)
    env.validator.script = [error]

    with pytest.raises(type(error)):
        env.validate(env.upload())

    assert _rows(env.firm_id, Firm)[0].demo_ai_used == 0
    assert _rows(env.firm_id) == []


def test_a_check_whose_result_is_not_needed_is_given_back(env: Env) -> None:
    _make_demo(env)
    upload_id = env.upload()
    env.validator.during = lambda: _other_run(env, upload_id)

    assert env.validate(upload_id) == "skipped"
    assert _rows(env.firm_id, Firm)[0].demo_ai_used == 0


def test_a_result_that_could_not_be_stored_gives_the_demo_check_back(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_demo(env)

    def _down(*_args: Any) -> str:
        raise DatabaseUnavailableError("", {}, Exception())

    monkeypatch.setattr(service, "_store", _down)

    with pytest.raises(DatabaseUnavailableError):
        env.validate(env.upload())
    assert _rows(env.firm_id, Firm)[0].demo_ai_used == 0


# --- the task -----------------------------------------------------------------------------------


@pytest.fixture
def retried(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The waits the task asked for, in seconds."""
    waits: list[int] = []

    def _retry(**options: Any) -> Retry:
        waits.append(options["countdown"])
        return Retry()

    monkeypatch.setattr(tasks.validate, "retry", _retry)
    return waits


def _run(
    env: Env,
    upload_id: UUID,
    *,
    retries: int = 0,
    redelivered: bool = False,
    replaces: UUID | None = None,
) -> None:
    tasks.validate.push_request(retries=retries, delivery_info={"redelivered": redelivered})
    try:
        old = str(replaces) if replaces else None
        tasks.validate.run(str(env.firm_id), str(upload_id), old)
    finally:
        tasks.validate.pop_request()


def test_the_task_checks_the_upload(env: Env) -> None:
    _run(env, env.upload())

    assert _only(env.firm_id).decision == "verified"


def _earlier_result(env: Env, upload_id: UUID, decision: str) -> UUID:
    """An hour old: the test's transaction gives every new row the same `created_at`."""
    earlier = datetime.now(UTC) - timedelta(hours=1)
    return make_classification(env.firm_id, upload_id, decision=decision, created_at=earlier)


def test_a_recheck_passes_through_the_queue_and_replaces_the_result(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload_id = env.upload()
    old = _earlier_result(env, upload_id, "mismatch")
    sent: list[tuple[str, ...]] = []
    monkeypatch.setattr(tasks.celery_app, "send_task", lambda _name, args: sent.append(args))

    tasks.enqueue_validation(env.firm_id, upload_id, old)
    tasks.validate.run(*sent[0])

    assert [row.decision for row in _rows(env.firm_id)] == ["mismatch", "verified"]


@pytest.mark.parametrize(("before", "kept"), [("mismatch", True), ("error", False)])
def test_a_failed_recheck_keeps_what_was_found_before(env: Env, before: str, kept: bool) -> None:
    """Otherwise the client's warning would vanish because the provider was down."""
    upload_id = env.upload("file-unavailable.png")
    old = _earlier_result(env, upload_id, before)

    _run(env, upload_id, retries=tasks.MAX_RETRIES, replaces=old)
    tasks.give_up(str(env.firm_id), str(upload_id), str(old))

    assert [row.decision for row in _rows(env.firm_id)] == ([before] if kept else [before, "error"])


def test_a_quota_error_is_retried_then_recorded(env: Env, retried: list[int]) -> None:
    upload_id = env.upload("file-unavailable.png")

    for retries in range(tasks.MAX_RETRIES):
        with pytest.raises(Retry):
            _run(env, upload_id, retries=retries)
    assert (retried, _rows(env.firm_id)) == ([60, 120, 240], [])

    _run(env, upload_id, retries=tasks.MAX_RETRIES)  # gives up without raising

    row = _only(env.firm_id)
    assert (row.decision, row.reason_codes) == ("error", ["provider_unavailable"])
    assert (row.provider, row.model, row.prompt_version) == ("fake", "fake-1", "v1")


def test_storage_trouble_is_retried_then_recorded(
    env: Env, retried: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    def _down(_key: str) -> Any:
        raise StorageError("down")

    monkeypatch.setattr(env.storage, "stream", _down)
    upload_id = env.upload()

    with pytest.raises(Retry):
        _run(env, upload_id)
    _run(env, upload_id, retries=tasks.MAX_RETRIES)

    assert _only(env.firm_id).reason_codes == ["check_failed"]


@pytest.mark.parametrize("error", [SoftTimeLimitExceeded(), RuntimeError("a bug")])
def test_an_unexpected_failure_is_recorded_and_still_raised(env: Env, error: Exception) -> None:
    env.validator.script = [error]

    with pytest.raises(type(error)):
        _run(env, env.upload())

    assert _only(env.firm_id).reason_codes == ["check_failed"]


def test_a_provider_that_is_not_set_up_still_leaves_a_result(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _missing() -> None:
        raise RuntimeError("no adapter or no key")

    monkeypatch.setattr(service, "get_document_validator", _missing)

    with pytest.raises(RuntimeError):
        _run(env, env.upload())

    row = _only(env.firm_id)
    assert (row.reason_codes, row.model) == (["check_failed"], "not configured")


def test_a_task_killed_at_the_time_limit_is_recorded_by_another(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[tuple[str, tuple[str, str]]] = []
    monkeypatch.setattr(tasks.celery_app, "send_task", lambda name, args: sent.append((name, args)))
    ids = [str(env.firm_id), str(env.upload())]

    tasks.validate.on_failure(RuntimeError(), "id", ids, {}, None)
    tasks.validate.on_failure(TimeLimitExceeded(180), "id", ids, {}, None)

    assert sent == [("classification.give_up", tuple(ids))]
    tasks.give_up(*ids)
    assert _only(env.firm_id).reason_codes == ["check_failed"]


def test_a_file_that_keeps_killing_the_worker_is_given_up(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lost worker's task comes back as redelivered; without a limit, for ever."""
    upload_id = env.upload()
    hits: list[str] = []

    def _enforce(_scope: str, rate: Any, who: str, **_options: Any) -> None:
        hits.append(who)
        if len(hits) > rate.limit:
            raise RateLimitedError(retry_after_seconds=60)

    monkeypatch.setattr(tasks, "enforce", _enforce)
    monkeypatch.setattr(service, "validate_upload", lambda *_ids: "killed")

    for _ in range(3):
        _run(env, upload_id, redelivered=True)

    assert _only(env.firm_id).reason_codes == ["check_failed"]
    assert len(set(hits)) == 1


def test_a_first_delivery_is_not_counted(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tasks, "enforce", lambda *_a, **_k: pytest.fail("counted"))

    _run(env, env.upload())


# --- when a check is queued -----------------------------------------------------------------------


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[UUID, UUID]]:
    calls: list[tuple[UUID, UUID]] = []
    monkeypatch.setattr(tasks, "enqueue_validation", lambda *ids: calls.append(ids[:2]) or True)
    return calls


def test_a_clean_scan_queues_the_check(env: Env, queued: list[tuple[UUID, UUID]]) -> None:
    upload_id = env.upload(status="scanning")

    assert scanning.scan(env.firm_id, upload_id) == "clean"
    assert queued == [(env.firm_id, upload_id)]


@pytest.mark.parametrize("limit", ["HOURLY", "DAILY"])
def test_a_firm_over_its_limit_gets_no_more_checks(
    valkey_client: redis.Redis,  # first: it resets the cached storage that `env` fills
    env: Env,
    queued: list[tuple[UUID, UUID]],
    monkeypatch: pytest.MonkeyPatch,
    limit: str,
) -> None:
    monkeypatch.setattr(queueing, f"AI_CHECKS_PER_FIRM_{limit}_RATE", "2/h")
    uploads = [env.upload(status="scanning") for _ in range(3)]

    outcomes = [scanning.scan(env.firm_id, upload_id) for upload_id in uploads]
    other_firm = uuid4()
    queueing.queue_automatic_check(other_firm, uploads[0])

    assert outcomes == ["clean"] * 3  # the files are still received
    assert queued == [
        (env.firm_id, uploads[0]),
        (env.firm_id, uploads[1]),
        (other_firm, uploads[0]),
    ]


def test_a_rejected_file_or_ai_off_queues_nothing(
    env: Env, queued: list[tuple[UUID, UUID]]
) -> None:
    scanning.scan(env.firm_id, env.upload("fake.pdf", PNG, status="scanning"))
    _set(env.firm_id, Firm, ai_enabled=False)
    scanning.scan(env.firm_id, env.upload(status="scanning"))

    assert queued == []


def test_the_broker_being_down_does_not_fail_the_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    def _down(*_args: Any, **_options: Any) -> None:
        raise OSError("redis://:secret@valkey")

    monkeypatch.setattr(tasks.celery_app, "send_task", _down)

    with capture_logs() as logs:
        assert tasks.enqueue_validation(uuid4(), uuid4()) is False
    assert "secret" not in str(logs)
