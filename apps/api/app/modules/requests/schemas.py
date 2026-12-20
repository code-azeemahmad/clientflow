"""Request and response bodies of the request endpoints (docs/api.md "Requests and items").

Request titles reach clients (portal, emails): one line, no links (`ItemTitle` rule).
"""

from datetime import date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from pydantic_core import PydanticCustomError

from app.core.pagination import DEFAULT_PAGE_SIZE, MAX_CURSOR_LENGTH, MAX_PAGE_SIZE
from app.core.validation import clean_note, raw_cap, refuse_nulls
from app.modules.classification.schemas import AiCheckOut
from app.modules.outbox.schemas import EmailOut
from app.modules.reminders.schemas import Reminders, RemindersUpdate
from app.modules.requests.models import MAX_LEAD_DAYS, ItemStatus, Recurrence, RequestStatus
from app.modules.templates.schemas import ItemTitle, TemplateItemIn
from app.modules.uploads.models import UploaderKind
from app.seed.catalog import MAX_ITEMS_PER_TEMPLATE


class Progress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    done: int  # accepted or not applicable
    total: int  # every item


class RequestSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    title: str
    due_date: date
    status: RequestStatus
    progress: Progress
    overdue: bool


# --- input ------------------------------------------------------------------------------------


class RecurrenceIn(BaseModel):
    """Repeat the request every period. Each one goes out as its period ends: `lead_days` before
    the first day of the following period."""

    model_config = ConfigDict(extra="forbid")

    every: Recurrence
    lead_days: Annotated[int, Field(ge=0, le=MAX_LEAD_DAYS)] = 3


class RecurrenceOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    every: Recurrence
    lead_days: int
    active: bool
    next_send_on: date | None  # null once stopped


class RequestCreate(BaseModel):
    """Items come from exactly one of `template_id` (copied) or `items`. With `recurrence`,
    `period_start` is required, the period's end follows from it, and the title gets the period
    added ("VAT return: Jan-Mar 2027")."""

    model_config = ConfigDict(extra="forbid")

    client_id: UUID
    template_id: UUID | None = None
    items: (
        Annotated[list[TemplateItemIn], Field(min_length=1, max_length=MAX_ITEMS_PER_TEMPLATE)]
        | None
    ) = None
    title: ItemTitle
    period_start: date | None = None
    period_end: date | None = None
    due_date: date  # today or later in the firm's time zone (checked by the service)
    assigned_user_id: UUID | None = None
    reminders: RemindersUpdate = RemindersUpdate()  # the practice's defaults for the rest
    recurrence: RecurrenceIn | None = None
    send_now: bool = False  # create and send in one step

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.template_id is None) == (self.items is None):
            raise PydanticCustomError(
                "template_or_items", "give exactly one of template_id or items"
            )
        _check_period(self.period_start, self.period_end)
        if self.recurrence is not None and self.period_start is None:
            raise PydanticCustomError(
                "recurrence_needs_period", "a recurring request needs a period_start"
            )
        return self


class RequestUpdate(BaseModel):
    """Only the fields sent change; `null` unassigns, and is refused for the other fields."""

    model_config = ConfigDict(extra="forbid")

    title: ItemTitle | None = None
    due_date: date | None = None
    assigned_user_id: UUID | None = None
    reminders: RemindersUpdate | None = None

    @model_validator(mode="after")
    def _no_nulls(self) -> Self:
        refuse_nulls(self, self.model_fields_set - {"assigned_user_id"})
        return self


ClientNote = Annotated[
    str,
    raw_cap(1000),
    AfterValidator(clean_note),
    StringConstraints(max_length=1000),
    AfterValidator(lambda value: value or None),
]
ReviewStatus = Literal["accepted", "rejected", "not_applicable", "missing"]
NOTED_STATUSES = ("rejected", "not_applicable")


class ItemUpdate(BaseModel):
    """A review action and/or a move. `status_note` goes with `rejected` (required) or
    `not_applicable` (optional) and is shown to the client."""

    model_config = ConfigDict(extra="forbid")

    status: ReviewStatus | None = None
    status_note: ClientNote | None = None
    position: Annotated[int, Field(ge=0, lt=MAX_ITEMS_PER_TEMPLATE)] | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        refuse_nulls(self, self.model_fields_set & {"status", "position"})
        if not self.model_fields_set:
            raise PydanticCustomError("empty_update", "send status or position")
        if self.status_note is not None and self.status not in NOTED_STATUSES:
            raise PydanticCustomError(
                "note_not_allowed", "status_note goes with rejected or not_applicable"
            )
        if self.status == "rejected" and self.status_note is None:
            raise PydanticCustomError("note_required", "rejecting needs a note for the client")
        return self


class RequestListQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: RequestStatus | None = None
    client_id: UUID | None = None
    due_before: date | None = None  # due on or before
    assigned_to: UUID | None = None
    limit: Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE
    cursor: Annotated[str, Field(max_length=MAX_CURSOR_LENGTH)] | None = None


EARLIEST_PERIOD, LATEST_PERIOD = date(2000, 1, 1), date(2100, 12, 31)


def _check_period(start: date | None, end: date | None) -> None:
    if any(d is not None and not EARLIEST_PERIOD <= d <= LATEST_PERIOD for d in (start, end)):
        raise PydanticCustomError("period_out_of_range", "periods must fall in 2000-2100")
    if end is not None and (start is None or end < start):
        raise PydanticCustomError("period_order", "period_end needs a period_start on or before it")


# --- output -----------------------------------------------------------------------------------


class ClientRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    display_name: str


class RequestItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: UUID
    title: str
    help_text: str | None
    expected_doc_type: str
    required: bool
    allow_multiple: bool
    position: int
    status: ItemStatus
    status_note: str | None
    reviewed_by: UUID | None
    reviewed_at: datetime | None


class RequestOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    client: ClientRef
    title: str
    period_start: date | None
    period_end: date | None
    due_date: date
    status: RequestStatus
    overdue: bool
    progress: Progress
    assigned_user_id: UUID | None
    created_by: UUID
    reminders: Reminders
    reminder_count: int
    next_reminder_at: datetime | None
    recurrence: RecurrenceOut | None  # null for a one-off request
    sent_at: datetime | None
    completed_at: datetime | None
    cancelled_at: datetime | None
    created_at: datetime
    updated_at: datetime


# What staff see of an upload: deleted and abandoned ones are left out.
StaffUploadStatus = Literal["pending_upload", "scanning", "clean", "infected", "rejected_type"]


class UploadOut(BaseModel):
    """A file of the request as staff see it. `item_id` is null once its item was removed
    (staff can move it to another item). Only `clean` files can be downloaded."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    item_id: UUID | None
    filename: str
    status: StaffUploadStatus
    content_type: str
    size_bytes: int
    page_count: int | None
    uploaded_by_kind: UploaderKind
    created_at: datetime
    scanned_at: datetime | None
    # null: not checked (yet, AI checks off or over the limit), or moved to another type since.
    ai_check: AiCheckOut | None


class RequestDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request: RequestOut
    items: list[RequestItemOut]
    uploads: list[UploadOut]  # oldest first; without deleted or abandoned ones
    emails: list[EmailOut]  # the newest ones to the client, newest first


class ReviewRequestRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    title: str
    period_start: date | None
    period_end: date | None
    due_date: date


class ReviewQueueItem(BaseModel):
    """An item waiting for staff, with what they need to decide."""

    model_config = ConfigDict(extra="forbid")

    item: RequestItemOut
    request: ReviewRequestRef
    client: ClientRef
    uploads: list[UploadOut]  # oldest first; none when the client says they don't have it
    has_problem: bool  # a file looks wrong or cannot be read
    waiting_since: datetime


class ReviewQueuePage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ReviewQueueItem]
    next_cursor: str | None


class RequestListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    client: ClientRef
    title: str
    due_date: date
    status: RequestStatus
    progress: Progress
    overdue: bool
    assigned_user_id: UUID | None


class RecurringRequest(BaseModel):
    """A running series, through its latest request (stop it with that request's id)."""

    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    title: str
    client: ClientRef
    every: Recurrence
    next_send_on: date  # in the past while it waits (working hours, daily limits, full plan)


class RecurringList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[RecurringRequest]  # the next to go out first; the plan caps how many there are


class RequestPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[RequestListItem]
    next_cursor: str | None


# --- sending and portal links (P4) ------------------------------------------------------------


class LinkEmailOut(BaseModel):
    """A new portal link was emailed to the client. The link itself is never returned.
    `suppressed`: demo practices send no email."""

    model_config = ConfigDict(extra="forbid")

    email_status: Literal["queued", "suppressed"]
    expires_at: datetime


class ReminderResult(BaseModel):
    """A reminder sent by hand. `next_reminder_at`: the next automatic one, if any."""

    model_config = ConfigDict(extra="forbid")

    email_status: Literal["queued", "suppressed"]
    next_reminder_at: datetime | None


class SendResult(LinkEmailOut):
    sent_at: datetime


class PreviewOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    redirect: Literal["/p/preview"]
