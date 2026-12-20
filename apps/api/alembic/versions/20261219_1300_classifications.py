"""0013 classifications: the result of each AI check of an upload

Revision ID: a4d7c2e91b58
Revises: 3e8b5d21c6f4
Create Date: 2026-12-19 13:00:00.000000+00:00

One row per run; the newest one of an upload counts. Every read happens inside a known firm, so
there is no definer function and the definer role gets no access.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from helpers.rls import enable_rls
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a4d7c2e91b58"
down_revision: str | Sequence[str] | None = "3e8b5d21c6f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PROVIDERS = "'gemini', 'anthropic', 'fake'"
_DECISIONS = "'verified', 'mismatch', 'needs_review', 'unreadable', 'error'"
_CHECKS = {
    "provider": f"provider IN ({_PROVIDERS})",
    "decision": f"decision IN ({_DECISIONS})",
    "model_length": "length(model) BETWEEN 1 AND 100",
    "prompt_version_length": "length(prompt_version) BETWEEN 1 AND 20",
    "expected_doc_type_length": "length(expected_doc_type) <= 64",
    "doc_type_length": "length(doc_type) <= 64",
    "reasons_length": "length(reasons) <= 500",
    "reason_codes_count": "cardinality(reason_codes) <= 10",
    "confidence_range": "confidence BETWEEN 0 AND 1",
    "name_match_score_range": "name_match_score BETWEEN 0 AND 1",
    "document_year_range": "document_year BETWEEN 2000 AND 2100",
    "input_tokens_non_negative": "input_tokens >= 0",
    "output_tokens_non_negative": "output_tokens >= 0",
    "cost_usd_non_negative": "cost_usd >= 0",
    "latency_ms_non_negative": "latency_ms >= 0",
}


def upgrade() -> None:
    op.create_table(
        "classifications",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("firm_id", sa.Uuid(), nullable=False),
        sa.Column("upload_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("expected_doc_type", sa.Text(), nullable=True),
        sa.Column("doc_type", sa.Text(), nullable=True),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("document_year", sa.SmallInteger(), nullable=True),
        sa.Column("name_match_score", sa.Numeric(precision=3, scale=2), nullable=True),
        sa.Column("is_legible", sa.Boolean(), nullable=True),
        sa.Column("confidence", sa.Numeric(precision=3, scale=2), nullable=True),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column(
            "reason_codes",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("reasons", sa.Text(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("cost_usd", sa.Numeric(precision=10, scale=6), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        *(
            sa.CheckConstraint(condition, name=op.f(f"ck_classifications_{name}"))
            for name, condition in _CHECKS.items()
        ),
        sa.ForeignKeyConstraint(
            ["firm_id"],
            ["firms.id"],
            name=op.f("fk_classifications_firm_id_firms"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "upload_id"],
            ["uploads.firm_id", "uploads.id"],
            name=op.f("fk_classifications_firm_id_uploads"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_classifications")),
    )
    op.create_index(
        "ix_classifications_firm_id_upload_id_created_at",
        "classifications",
        ["firm_id", "upload_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_classifications_firm_id_decision_created_at",
        "classifications",
        ["firm_id", "decision", "created_at"],
    )
    enable_rls("classifications")


def downgrade() -> None:
    op.drop_table("classifications")
