"""AI document check contract (docs/ai-validation.md §3). One call per file, no retries here: the
task decides (T6.3).

The document and everything the model answers are untrusted (docs/security.md §7). Errors carry
a status or a field name, never the model's output or the document.
"""

import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Annotated, Any, Protocol

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    WithJsonSchema,
)

from app.seed.catalog import doc_type_codes, doc_types

MAX_NAMES = 5
MAX_NAME_CHARS = 120
MAX_REASONS_CHARS = 300
MIN_YEAR, MAX_YEAR = 2000, 2100


class ValidatorError(Exception):
    """The check gave no result."""


class ValidatorUnavailableError(ValidatorError):
    """Worth retrying later: rate limit, outage, timeout."""


class ValidatorRefusedError(ValidatorError):
    """Retrying cannot help: bad key, unknown model, a file the provider does not take."""


class InvalidOutputError(ValidatorError):
    """The model answered, but not with a usable `ValidatorOutput`. The tokens were still used."""

    def __init__(self, reason: str, *, input_tokens: int = 0, output_tokens: int = 0) -> None:
        super().__init__(reason)
        self.input_tokens, self.output_tokens = input_tokens, output_tokens


def _known_doc_type(code: str) -> str:
    if code not in doc_type_codes():
        raise ValueError("unknown doc type")
    return code


def _clean_text(limit: int) -> BeforeValidator:
    """Printable and cut to `limit`: providers do not enforce `maxLength`, a long sentence is no
    reason to lose the check, and Postgres refuses NUL."""

    def clean(value: object) -> object:
        if not isinstance(value, str):
            return value
        printable = "".join(" " if unicodedata.category(c)[0] == "C" else c for c in value)
        return " ".join(printable.split())[:limit]

    return BeforeValidator(clean)


def _iso_date(value: object) -> object:
    """Pydantic would also read numbers as dates."""
    if isinstance(value, str | date) or value is None:
        return value
    raise ValueError("not a date string")


def _plausible(value: date) -> date:
    """As `document_year`; date arithmetic in the checks must not overflow either."""
    if not MIN_YEAR <= value.year <= MAX_YEAR:
        raise ValueError("year out of range")
    return value


DocumentDate = Annotated[date, BeforeValidator(_iso_date), AfterValidator(_plausible)]
DocTypeCode = Annotated[
    str,
    AfterValidator(_known_doc_type),
    WithJsonSchema({"type": "string", "enum": [doc_type.code for doc_type in doc_types()]}),
]
Name = Annotated[str, _clean_text(MAX_NAME_CHARS)]


class ValidatorOutput(BaseModel):
    """What the model says it saw. Suggestions only: `checks.py` decides (T6.3)."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    doc_type: DocTypeCode
    period_start: DocumentDate | None
    period_end: DocumentDate | None
    document_year: int | None = Field(ge=MIN_YEAR, le=MAX_YEAR)
    person_names: list[Name] = Field(max_length=MAX_NAMES)
    issuer: Name | None
    is_legible: bool
    confidence: float = Field(ge=0, le=1)
    reasons: Annotated[str, _clean_text(MAX_REASONS_CHARS)]


def output_schema() -> dict[str, Any]:
    return ValidatorOutput.model_json_schema()


def parse_output(
    text: str | None, *, input_tokens: int = 0, output_tokens: int = 0
) -> ValidatorOutput:
    """Raises `InvalidOutputError`, naming the failing fields only."""
    if not text:
        reason = "empty answer"
    else:
        try:
            return ValidatorOutput.model_validate_json(text)
        except ValidationError as exc:
            reason = _describe(exc)
    # Outside the except block: a chained ValidationError would carry the model's output.
    raise InvalidOutputError(reason, input_tokens=input_tokens, output_tokens=output_tokens)


def _describe(exc: ValidationError) -> str:
    """Our own field names and Pydantic's error types. An unknown key is the model's own text."""
    errors = exc.errors(include_input=False, include_context=False, include_url=False)
    fields = {
        f"{error['loc'][0]}: {error['type']}"
        for error in errors
        if error["loc"] and error["loc"][0] in ValidatorOutput.model_fields
    }
    return "invalid answer: " + (", ".join(sorted(fields)) or errors[0]["type"])


@dataclass(frozen=True)
class DocumentToCheck:
    """The file and the two prompts (modules/classification/prompt.py) are all a provider gets.
    The last four fields are for the fake only: the file name is the client's text and must
    never reach a provider."""

    data: bytes = field(repr=False)
    content_type: str
    system_prompt: str = field(repr=False)
    user_prompt: str = field(repr=False)
    expected_doc_type: str
    period_start: date | None = None
    period_end: date | None = None
    filename: str = field(default="", repr=False)


@dataclass(frozen=True)
class ValidatorResult:
    output: ValidatorOutput = field(repr=False)
    model: str
    input_tokens: int
    output_tokens: int  # thinking included: it is billed as output
    latency_ms: int


class DocumentValidator(Protocol):
    provider: str
    model: str

    def validate(self, document: DocumentToCheck) -> ValidatorResult:
        """Raises `ValidatorUnavailableError`, `ValidatorRefusedError` or `InvalidOutputError`."""
        ...
