"""AI check results (docs/database.md §3.3, docs/ai-validation.md). RLS by firm.

One row per run: checking an upload again adds a row, and the newest one counts. Rows hold
metadata only, never text extracted from the document (docs/security.md §7). The model's values
are suggestions: a decision here never accepts an item.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal, get_args
from uuid import UUID

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    SmallInteger,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, check_in

Provider = Literal["gemini", "anthropic", "fake"]
Decision = Literal["verified", "mismatch", "needs_review", "unreadable", "error"]
PROVIDERS: tuple[str, ...] = get_args(Provider)
DECISIONS: tuple[str, ...] = get_args(Decision)


class Classification(Base):
    __tablename__ = "classifications"
    __table_args__ = (
        CheckConstraint(check_in("provider", PROVIDERS), name="provider"),
        CheckConstraint(check_in("decision", DECISIONS), name="decision"),
        CheckConstraint("length(model) BETWEEN 1 AND 100", name="model_length"),
        CheckConstraint("length(prompt_version) BETWEEN 1 AND 20", name="prompt_version_length"),
        CheckConstraint("length(expected_doc_type) <= 64", name="expected_doc_type_length"),
        CheckConstraint("length(doc_type) <= 64", name="doc_type_length"),
        CheckConstraint("length(reasons) <= 500", name="reasons_length"),
        CheckConstraint("cardinality(reason_codes) <= 10", name="reason_codes_count"),
        CheckConstraint("confidence BETWEEN 0 AND 1", name="confidence_range"),
        CheckConstraint("name_match_score BETWEEN 0 AND 1", name="name_match_score_range"),
        CheckConstraint("document_year BETWEEN 2000 AND 2100", name="document_year_range"),
        CheckConstraint("input_tokens >= 0", name="input_tokens_non_negative"),
        CheckConstraint("output_tokens >= 0", name="output_tokens_non_negative"),
        CheckConstraint("cost_usd >= 0", name="cost_usd_non_negative"),
        CheckConstraint("latency_ms >= 0", name="latency_ms_non_negative"),
        ForeignKeyConstraint(
            ["firm_id", "upload_id"],
            ["uploads.firm_id", "uploads.id"],
            ondelete="CASCADE",
        ),
        Index(
            "ix_classifications_firm_id_upload_id_created_at",
            "firm_id",
            "upload_id",
            text("created_at DESC"),
        ),
        Index(
            "ix_classifications_firm_id_decision_created_at", "firm_id", "decision", "created_at"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    firm_id: Mapped[UUID] = mapped_column(ForeignKey("firms.id", ondelete="CASCADE"))
    upload_id: Mapped[UUID]
    provider: Mapped[str]
    model: Mapped[str]
    prompt_version: Mapped[str]
    # The item's type when the check ran; NULL: the upload was not filed under an item. A result
    # whose value differs from the item's current type is out of date (moved upload, edited item).
    expected_doc_type: Mapped[str | None]
    doc_type: Mapped[str | None]  # what the model saw: seed/doc_types.json
    # As the model gave them: the end can be before the start.
    period_start: Mapped[date | None]
    period_end: Mapped[date | None]
    document_year: Mapped[int | None] = mapped_column(SmallInteger)
    name_match_score: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    is_legible: Mapped[bool | None]
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    decision: Mapped[str]
    reason_codes: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )
    reasons: Mapped[str | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    latency_ms: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
