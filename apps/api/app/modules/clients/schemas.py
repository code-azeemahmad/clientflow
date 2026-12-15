"""Request and response bodies of the client endpoints (docs/api.md "Clients")."""

from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from app.core.pagination import DEFAULT_PAGE_SIZE, MAX_CURSOR_LENGTH, MAX_PAGE_SIZE
from app.core.request_context import strip_control_characters
from app.core.validation import clean_name, one_line
from app.modules.auth.schemas import EmailAddress
from app.modules.clients.models import EmailStatus
from app.modules.requests.schemas import RequestSummary

MAX_DISPLAY_NAME = 200
MAX_SECONDARY_NAMES = 10  # CHECK on clients.secondary_names
MAX_NOTES = 2000
MAX_SEARCH = 100
REQUIRED_FIELDS = frozenset({"display_name", "email", "secondary_names"})


def _notes(value: str) -> str:
    """Several lines allowed; other control and invisible characters are dropped."""
    lines = (strip_control_characters(line).rstrip() for line in value.splitlines())
    return "\n".join(lines).strip()


# Client names go into emails sent from our domain: one line, nothing a mail client links.
ClientName = Annotated[
    str, AfterValidator(clean_name), StringConstraints(min_length=1, max_length=MAX_DISPLAY_NAME)
]
Phone = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9 ().-]{3,40}$", max_length=40)
]
ExternalRef = Annotated[
    str, AfterValidator(one_line), StringConstraints(min_length=1, max_length=100)
]
Notes = Annotated[str, AfterValidator(_notes), StringConstraints(max_length=MAX_NOTES)]
SecondaryNames = Annotated[list[ClientName], Field(max_length=MAX_SECONDARY_NAMES)]


class ClientCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: ClientName
    email: EmailAddress
    secondary_names: SecondaryNames = []
    phone: Phone | None = None
    external_ref: ExternalRef | None = None
    notes: Notes | None = None

    @field_validator("notes")
    @classmethod
    def _blank_notes_are_none(cls, value: str | None) -> str | None:
        return value or None


class ClientUpdate(BaseModel):
    """Only the fields sent change. `null` clears `phone`, `external_ref` and `notes`; the other
    fields cannot be empty, so `null` for them is a `422`."""

    model_config = ConfigDict(extra="forbid")

    display_name: ClientName | None = None
    email: EmailAddress | None = None
    secondary_names: SecondaryNames | None = None
    phone: Phone | None = None
    external_ref: ExternalRef | None = None
    notes: Notes | None = None

    @field_validator("notes")
    @classmethod
    def _blank_notes_are_none(cls, value: str | None) -> str | None:
        return value or None

    @model_validator(mode="after")
    def _required_fields_are_not_null(self) -> Self:
        for name in REQUIRED_FIELDS & self.model_fields_set:
            if getattr(self, name) is None:
                raise PydanticCustomError("not_nullable", "{field} cannot be null", {"field": name})
        return self


class ClientListQuery(BaseModel):
    """Query string of `GET /clients`."""

    model_config = ConfigDict(extra="forbid")

    q: Annotated[str, AfterValidator(one_line), StringConstraints(max_length=MAX_SEARCH)] | None = (
        None
    )
    archived: bool = False
    limit: Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE
    cursor: Annotated[str, StringConstraints(max_length=MAX_CURSOR_LENGTH)] | None = None


class ArchiveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cancel_open_requests: bool = False


class ClientOut(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: UUID
    display_name: str
    email: str
    secondary_names: list[str]
    phone: str | None
    external_ref: str | None
    notes: str | None
    email_status: EmailStatus
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ClientListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    display_name: str
    email: str
    open_requests: int
    email_status: EmailStatus


class ClientPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ClientListItem]
    next_cursor: str | None


class ClientWorkspace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client: ClientOut
    requests: list[RequestSummary]
