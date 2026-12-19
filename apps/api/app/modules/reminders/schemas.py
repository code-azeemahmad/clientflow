"""How a request is chased: its own settings, and the practice's defaults for new requests."""

from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.validation import refuse_nulls

IntervalDays = Annotated[int, Field(ge=1, le=30)]
MaxReminders = Annotated[int, Field(ge=0, le=20)]


class Reminders(BaseModel):
    """The defaults here hold until a practice sets its own (`firms.reminder_defaults`)."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    enabled: bool = True
    interval_days: IntervalDays = 3
    overdue_interval_days: IntervalDays = 2
    send_on_due_date: bool = True
    max_reminders: MaxReminders = 6


class RemindersUpdate(BaseModel):
    """Only the fields sent change."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    interval_days: IntervalDays | None = None
    overdue_interval_days: IntervalDays | None = None
    send_on_due_date: bool | None = None
    max_reminders: MaxReminders | None = None

    @model_validator(mode="after")
    def _no_nulls(self) -> Self:
        refuse_nulls(self, self.model_fields_set)
        return self

    def over(self, current: Reminders) -> Reminders:
        return current.model_copy(update=self.model_dump(exclude_unset=True))
