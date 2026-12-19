"""The AI check of a clean upload (docs/ai-validation.md §2, FR-AI-01 to 03). Never imports
FastAPI. Run by the `classification.validate` task; safe to run twice.

1. Read the upload, its item's expected type, the request's period and the client's names.
2. Fetch the file and ask the model, with no transaction or lock held.
3. Decide in code (`checks.py`) and store the result, if the file is still clean and still filed
   under an item of the same type: otherwise it was checked against the wrong thing (D-47).

Never changes an item. The names, issuer and sentence the model returns are neither stored nor
logged: a row keeps the type, dates, scores and our own reason codes (docs/security.md §7).
"""

from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal
from typing import Literal
from uuid import UUID

import structlog
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.plans import DEMO_MAX_AI_CHECKS
from app.integrations.llm import get_document_validator
from app.integrations.llm.base import (
    DocumentToCheck,
    InvalidOutputError,
    ValidatorOutput,
    ValidatorRefusedError,
    ValidatorResult,
)
from app.integrations.storage import get_storage
from app.integrations.storage.base import ObjectNotFoundError
from app.modules.classification.checks import Expected, ReasonCode, Verdict, decide
from app.modules.classification.documents import (
    PasswordProtectedError,
    UnreadablePdfError,
    prepare,
)
from app.modules.classification.models import Classification
from app.modules.classification.prompt import (
    JSON_REMINDER,
    PROMPT_VERSION,
    system_prompt,
    user_prompt,
)
from app.modules.clients.models import Client
from app.modules.firms.models import Firm
from app.modules.notifications.service import notify_request
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.requests.service import CHASING_STATUSES
from app.modules.uploads.models import Upload

log = structlog.get_logger()

_HUNDREDTH = Decimal("0.01")
_NOTIFIED = ("mismatch", "unreadable")

FailureCode = Literal["provider_unavailable", "check_failed"]


@dataclass(frozen=True)
class _Target:
    request_id: UUID
    object_key: str
    content_type: str
    filename: str
    expected: Expected
    threshold: float
    is_demo: bool
    replaces: UUID | None


@dataclass(frozen=True)
class _Answer:
    """What one run found, ready to store."""

    verdict: Verdict
    output: ValidatorOutput | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None


def validate_upload(firm_id: UUID, upload_id: UUID, replaces: UUID | None = None) -> str:
    """Check the upload and store the result; returns the decision, or `skipped`.
    `replaces` is the result staff asked to check again: any newer one ends the work.

    Raises `ValidatorUnavailableError` or `StorageError` for the task to retry. A demo firm is
    charged one check per result that needed the model."""
    target = _load(firm_id, upload_id, replaces)
    if target is None:
        return "skipped"
    try:
        data = _fetch(target)
    except ObjectNotFoundError:  # deleted or purged meanwhile
        return "skipped"
    except PasswordProtectedError:
        answer = _Answer(Verdict("unreadable", ("password_protected",)))
    except UnreadablePdfError:
        answer = _error("check_failed")
    else:
        return _ask_and_store(firm_id, upload_id, target, data)
    return _store(firm_id, upload_id, target, answer)


def _ask_and_store(firm_id: UUID, upload_id: UUID, target: _Target, data: bytes) -> str:
    """A demo firm pays for a check only when it leaves a result."""
    if not target.is_demo:
        return _store(firm_id, upload_id, target, _ask(target, data))
    if not _take_demo_check(firm_id):
        return _store(firm_id, upload_id, target, _error("demo_quota"))
    try:
        outcome = _store(firm_id, upload_id, target, _ask(target, data))
    except Exception:  # a retry counts again
        _return_demo_check(firm_id)
        raise
    if outcome == "skipped":
        _return_demo_check(firm_id)
    return outcome


def record_failure(
    firm_id: UUID, upload_id: UUID, code: FailureCode, replaces: UUID | None = None
) -> str:
    """The task gave up: staff see that the file was not checked and review it themselves."""
    target = _load(firm_id, upload_id, replaces)
    if target is None:
        return "skipped"
    return _store(firm_id, upload_id, target, _error(code))


def _error(code: ReasonCode) -> _Answer:
    return _Answer(Verdict("error", (code,)))


# --- 1. what to check ---------------------------------------------------------------------------


def _load(firm_id: UUID, upload_id: UUID, replaces: UUID | None) -> _Target | None:
    """None when there is nothing to do: AI checks off, the firm or request gone (a check can wait
    in the queue for a while), the file not clean, or already checked against this type."""
    with tenant_session(firm_id) as db:
        row = db.execute(
            select(Upload, RequestItem.expected_doc_type, DocumentRequest, Client, Firm)
            .join(
                DocumentRequest,
                (DocumentRequest.firm_id == Upload.firm_id)
                & (DocumentRequest.id == Upload.request_id),
            )
            .join(
                Client,
                (Client.firm_id == DocumentRequest.firm_id)
                & (Client.id == DocumentRequest.client_id),
            )
            .join(Firm, Firm.id == Upload.firm_id)
            .outerjoin(
                RequestItem,
                (RequestItem.firm_id == Upload.firm_id) & (RequestItem.id == Upload.item_id),
            )
            .where(Upload.firm_id == firm_id, Upload.id == upload_id, Upload.status == "clean")
        ).one_or_none()
        if row is None:
            return None
        upload, doc_type, request, client, firm = row
        if not _wants_checks(firm) or request.status == "cancelled":
            return None
        if _answered(_newest(db, firm_id, upload_id), doc_type, replaces):
            return None
        return _Target(
            request_id=upload.request_id,
            object_key=upload.object_key,
            content_type=upload.detected_content_type or upload.declared_content_type,
            filename=upload.original_filename,
            expected=Expected(
                doc_type,
                request.period_start,
                request.period_end,
                (client.display_name, *client.secondary_names),
            ),
            threshold=float(firm.ai_confidence_threshold),
            is_demo=firm.is_demo,
            replaces=replaces,
        )


def _wants_checks(firm: Firm) -> bool:
    expired = firm.demo_expires_at is not None and firm.demo_expires_at <= datetime.now(UTC)
    return firm.ai_enabled and firm.deleted_at is None and not expired


def _newest(db: Session, firm_id: UUID, upload_id: UUID) -> Classification | None:
    return db.scalars(
        select(Classification)
        .where(Classification.firm_id == firm_id, Classification.upload_id == upload_id)
        .order_by(Classification.created_at.desc(), Classification.id.desc())
        .limit(1)
    ).first()


def _answered(newest: Classification | None, doc_type: str | None, replaces: UUID | None) -> bool:
    """The newest result still answers the question. An older one does not count: a file moved
    to another type and back is checked again."""
    return newest is not None and newest.id != replaces and newest.expected_doc_type == doc_type


def _is_answer(newest: Classification | None, doc_type: str | None) -> bool:
    return (
        newest is not None and newest.decision != "error" and newest.expected_doc_type == doc_type
    )


# --- 2. the check, without a transaction ----------------------------------------------------------


def _fetch(target: _Target) -> bytes:
    with closing(get_storage().stream(target.object_key)) as chunks:
        data = b"".join(chunks)
    return prepare(data, target.content_type)


def _ask(target: _Target, data: bytes) -> _Answer:
    """One call, and one more if the answer is unusable."""
    used_input = used_output = 0
    for rules in (system_prompt(), f"{system_prompt()}\n\n{JSON_REMINDER}"):
        try:
            result = get_document_validator().validate(_document(target, data, rules))
        except InvalidOutputError as exc:
            log.warning("classification_invalid_output", error=str(exc))  # field names only
            used_input += exc.input_tokens
            used_output += exc.output_tokens
            continue
        except ValidatorRefusedError as exc:  # our own text: a status code
            log.error("classification_refused", error=str(exc))
            return _error("provider_refused")
        return _answer(result, target, used_input, used_output)
    return _Answer(
        Verdict("needs_review", ("invalid_output",)),
        input_tokens=used_input,
        output_tokens=used_output,
    )


def _document(target: _Target, data: bytes, rules: str) -> DocumentToCheck:
    expected = target.expected
    doc_type = expected.doc_type or "other"
    return DocumentToCheck(
        data=data,
        content_type=target.content_type,
        system_prompt=rules,
        user_prompt=user_prompt(doc_type, expected.period_start, expected.period_end),
        expected_doc_type=doc_type,
        period_start=expected.period_start,
        period_end=expected.period_end,
        filename=target.filename,
    )


def _answer(result: ValidatorResult, target: _Target, used_input: int, used_output: int) -> _Answer:
    return _Answer(
        decide(result.output, target.expected, target.threshold),
        result.output,
        used_input + result.input_tokens,
        used_output + result.output_tokens,
        result.latency_ms,
    )


def _take_demo_check(firm_id: UUID) -> bool:
    """Count one check, atomically; False when a demo firm has used them all (FR-DEMO-02)."""
    with tenant_session(firm_id) as db:
        taken = db.execute(
            update(Firm)
            .where(Firm.id == firm_id, Firm.demo_ai_used < DEMO_MAX_AI_CHECKS)
            .values(demo_ai_used=Firm.demo_ai_used + 1)
            .returning(Firm.id)
        ).scalar_one_or_none()
    return taken is not None


def _return_demo_check(firm_id: UUID) -> None:
    with tenant_session(firm_id) as db:
        db.execute(
            update(Firm)
            .where(Firm.id == firm_id, Firm.demo_ai_used > 0)
            .values(demo_ai_used=Firm.demo_ai_used - 1)
        )


# --- 3. the result --------------------------------------------------------------------------------


def _store(firm_id: UUID, upload_id: UUID, target: _Target, answer: _Answer) -> str:
    """Lock order document_requests -> request_items -> uploads, as the scan. The request lock
    also stops two runs of the same check from both storing a result."""
    with tenant_session(firm_id) as db:
        request = _locked_request(db, firm_id, upload_id)
        if request is None:
            return "skipped"
        upload, item = _locked_upload(db, firm_id, upload_id)
        doc_type = item.expected_doc_type if item is not None else None
        if upload is None or doc_type != target.expected.doc_type:
            return "skipped"  # deleted, or moved: the move queued its own check
        newest = _newest(db, firm_id, upload_id)
        if _answered(newest, doc_type, target.replaces):
            return "skipped"
        if answer.verdict.decision == "error" and _is_answer(newest, doc_type):
            # Staff asked again and it failed: what the file was found to be still stands.
            log.warning("ai_recheck_failed", upload_id=str(upload_id))
            return "skipped"
        db.add(_row(firm_id, upload_id, doc_type, answer))
        verdict = answer.verdict
        if verdict.decision in _NOTIFIED and request.status in CHASING_STATUSES:
            notify_request(
                db,
                request,
                "upload_mismatch" if verdict.decision == "mismatch" else "upload_unreadable",
                item_title=item.title if item is not None else None,
                payload={"upload_id": str(upload_id)},
            )
    log.info(
        "upload_classified",
        upload_id=str(upload_id),
        decision=verdict.decision,
        reason_codes=list(verdict.reason_codes),
        latency_ms=answer.latency_ms,
    )
    return verdict.decision


def _locked_request(db: Session, firm_id: UUID, upload_id: UUID) -> DocumentRequest | None:
    """An upload never changes request, so its id can be read before the lock."""
    request_id = db.execute(
        select(Upload.request_id).where(Upload.firm_id == firm_id, Upload.id == upload_id)
    ).scalar_one_or_none()
    return db.execute(
        select(DocumentRequest)
        .where(DocumentRequest.firm_id == firm_id, DocumentRequest.id == request_id)
        .with_for_update(key_share=True)
    ).scalar_one_or_none()


def _locked_upload(
    db: Session, firm_id: UUID, upload_id: UUID
) -> tuple[Upload | None, RequestItem | None]:
    """The clean upload and its item. Moves and deletes lock the request first, so with it
    locked the item cannot change; the upload is locked against the client's own delete."""
    upload = db.execute(
        select(Upload)
        .where(Upload.firm_id == firm_id, Upload.id == upload_id, Upload.status == "clean")
        .with_for_update(read=True)
    ).scalar_one_or_none()
    if upload is None or upload.item_id is None:
        return upload, None
    item = db.execute(
        select(RequestItem).where(RequestItem.firm_id == firm_id, RequestItem.id == upload.item_id)
    ).scalar_one_or_none()
    return upload, item


def _row(firm_id: UUID, upload_id: UUID, doc_type: str | None, answer: _Answer) -> Classification:
    """`cost_usd` stays empty: the free tier costs nothing, and the evaluation estimates the paid
    price from the tokens. `reasons` stays empty too (see the module doc)."""
    provider, model = _provider()
    output, verdict = answer.output, answer.verdict
    return Classification(
        firm_id=firm_id,
        upload_id=upload_id,
        provider=provider,
        model=model,
        prompt_version=PROMPT_VERSION,
        expected_doc_type=doc_type,
        doc_type=output.doc_type if output else None,
        period_start=output.period_start if output else None,
        period_end=output.period_end if output else None,
        document_year=output.document_year if output else None,
        name_match_score=_score(verdict.name_score),
        is_legible=output.is_legible if output else None,
        confidence=_score(output.confidence if output else None),
        decision=verdict.decision,
        reason_codes=list(verdict.reason_codes),
        input_tokens=answer.input_tokens,
        output_tokens=answer.output_tokens,
        latency_ms=answer.latency_ms,
    )


def _provider() -> tuple[str, str]:
    """Also names the model that was not reached, or the provider with no adapter or key."""
    try:
        validator = get_document_validator()
    except RuntimeError:
        return get_settings().llm_provider, "not configured"
    return validator.provider, validator.model


def _score(value: float | None) -> Decimal | None:
    """Two decimals, rounded down: 0.899 must not be shown as having reached 0.90."""
    if value is None:
        return None
    return Decimal(str(value)).quantize(_HUNDREDTH, rounding=ROUND_DOWN)
