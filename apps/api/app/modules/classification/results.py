"""Reading AI results. The newest counts, and only while the file is still filed under an item of
the type it was checked against (D-47). Never imports FastAPI."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session, aliased

from app.modules.classification.models import Classification, Decision
from app.modules.classification.schemas import AiCheckOut
from app.modules.requests.models import RequestItem
from app.modules.uploads.models import Upload

# The file is probably not what was asked for, or cannot be read: people are told.
PROBLEMS: tuple[Decision, ...] = ("mismatch", "unreadable")


def current_results(
    db: Session, firm_id: UUID, upload_ids: Collection[UUID]
) -> dict[UUID, Classification]:
    """Each upload's result; uploads without a current one are left out."""
    if not upload_ids:
        return {}
    newest = aliased(
        Classification,
        select(Classification)
        .where(Classification.firm_id == firm_id, Classification.upload_id.in_(upload_ids))
        .ext(distinct_on(Classification.upload_id))
        .order_by(
            Classification.upload_id, Classification.created_at.desc(), Classification.id.desc()
        )
        .subquery(),
    )
    rows = db.scalars(
        select(newest)
        .join(Upload, (Upload.firm_id == newest.firm_id) & (Upload.id == newest.upload_id))
        .outerjoin(
            RequestItem,
            (RequestItem.firm_id == Upload.firm_id) & (RequestItem.id == Upload.item_id),
        )
        .where(newest.expected_doc_type.is_not_distinct_from(RequestItem.expected_doc_type))
    )
    return {row.upload_id: row for row in rows}


def to_out(result: Classification | None) -> AiCheckOut | None:
    if result is None:
        return None
    return AiCheckOut.model_validate(  # validated: the columns are plain text in the model
        {
            "decision": result.decision,
            "reason_codes": result.reason_codes,
            "doc_type": result.doc_type,
            "period_start": result.period_start,
            "period_end": result.period_end,
            "document_year": result.document_year,
            "is_legible": result.is_legible,
            "confidence": result.confidence,
            "name_match_score": result.name_match_score,
            "checked_at": result.created_at,
        }
    )
