"""Request and response bodies of the firm, member and invite endpoints."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.modules.auth.schemas import MAX_PASSWORD_INPUT, EmailAddress, Name, Timezone
from app.modules.firms.models import MemberRole, PlanCode
from app.modules.reminders.schemas import Reminders, RemindersUpdate


class FirmSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: UUID
    name: str
    slug: str
    country: str
    timezone: str
    ai_enabled: bool
    ai_confidence_threshold: Decimal
    retention_months: int
    reminder_defaults: Reminders  # what new requests start from
    plan_code: PlanCode
    trial_ends_at: datetime | None
    is_demo: bool


class FirmSettingsUpdate(BaseModel):
    """Only the fields sent are changed. So are those of `reminder_defaults`."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    timezone: Timezone | None = None
    ai_enabled: bool | None = None
    ai_confidence_threshold: Decimal | None = Field(
        default=None, ge=Decimal("0.50"), le=Decimal("0.99"), decimal_places=2
    )
    retention_months: int | None = Field(default=None, ge=3, le=24)
    reminder_defaults: RemindersUpdate | None = None


class Member(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    full_name: str
    email: str
    role: MemberRole


class MemberList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[Member]


class InviteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailAddress
    role: MemberRole


class InviteResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str
    role: MemberRole
    expires_at: datetime


class Invite(BaseModel):
    """A pending invitation. `invited_by_name` is None when the sender is unknown or deleted."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    email: str
    role: MemberRole
    invited_by_name: str | None
    created_at: datetime
    expires_at: datetime


class InviteList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[Invite]


class AcceptInviteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")  # `new_token()`
    full_name: Name
    password: SecretStr = Field(max_length=MAX_PASSWORD_INPUT)
