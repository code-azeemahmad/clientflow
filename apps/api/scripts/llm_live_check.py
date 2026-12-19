"""One real call to Gemini with a made-up bank statement (docs/ai-validation.md §5).

Run by hand, with `GEMINI_API_KEY` (and optionally `GEMINI_MODEL`) in the environment:

    cd apps/api && uv run python scripts/llm_live_check.py

It sends a synthetic document only, and never prints the key. Record the model, tokens and
latency in progress.md.
"""

import os
import sys
from datetime import date
from io import BytesIO
from pathlib import Path

from reportlab.pdfgen.canvas import Canvas

API_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_ROOT))  # `app` when run as a script (pytest sets this itself)

from app.core.config import Settings  # noqa: E402
from app.integrations.llm.base import DocumentToCheck, ValidatorError  # noqa: E402
from app.integrations.llm.gemini import GeminiValidator  # noqa: E402
from app.modules.classification.prompt import (  # noqa: E402
    PROMPT_VERSION,
    system_prompt,
    user_prompt,
)

EXPECTED, START, END = "bank_statement", date(2026, 4, 1), date(2026, 6, 30)
LINES = (
    "SAMPLE - NOT A REAL DOCUMENT",
    "Sample Bank plc - Current account statement",
    "Account holder: Jane Sample",
    "Statement period: 1 April 2026 to 30 June 2026",
    "01 Apr 2026  Opening balance        1,200.00",
    "14 May 2026  Card payment  -45.10   1,154.90",
    "30 Jun 2026  Closing balance        1,154.90",
)


def _statement() -> bytes:
    buffer = BytesIO()
    canvas = Canvas(buffer)
    for number, line in enumerate(LINES):
        canvas.drawString(72, 760 - 24 * number, line)
    canvas.save()
    return buffer.getvalue()


def main() -> int:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        print("GEMINI_API_KEY is not set")
        return 2
    model = os.environ.get("GEMINI_MODEL") or str(Settings.model_fields["gemini_model"].default)
    document = DocumentToCheck(
        data=_statement(),
        content_type="application/pdf",
        system_prompt=system_prompt(),
        user_prompt=user_prompt(EXPECTED, START, END),
        expected_doc_type=EXPECTED,
        period_start=START,
        period_end=END,
    )
    print(f"model {model}, prompt {PROMPT_VERSION}")
    try:
        result = GeminiValidator(key, model).validate(document)
    except ValidatorError as exc:
        print(f"FAILED: {type(exc).__name__}: {exc}")
        return 1
    output = result.output
    print(output.model_dump_json(indent=2))
    print(f"tokens in/out {result.input_tokens}/{result.output_tokens}, {result.latency_ms} ms")
    matches = (output.doc_type, output.period_start, output.period_end) == (EXPECTED, START, END)
    print("OK" if matches else "UNEXPECTED ANSWER")
    return 0 if matches else 1


if __name__ == "__main__":
    sys.exit(main())
