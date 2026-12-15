"""Request bodies of the auth endpoints."""

from functools import cache
from typing import Annotated
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from app.core.request_context import strip_control_characters
from app.core.validation import MAX_EMAIL_LENGTH, is_single_address
from app.modules.firms.models import MemberRole, PlanCode

MAX_NAME_LENGTH = 120  # CHECKs on firms.name and users.full_name
# Well above the 128-character rule, so the client gets `too_long` rather than a bare error.
MAX_PASSWORD_INPUT = 256
# Names browsers still report (`Intl.DateTimeFormat`) that the slim production image lacks
# (Debian moved them to `tzdata-legacy`). Stored under the current name.
LEGACY_TIMEZONES = {
    "Africa/Asmera": "Africa/Asmara",
    "America/Buenos_Aires": "America/Argentina/Buenos_Aires",
    "America/Catamarca": "America/Argentina/Catamarca",
    "America/Cordoba": "America/Argentina/Cordoba",
    "America/Godthab": "America/Nuuk",
    "America/Indianapolis": "America/Indiana/Indianapolis",
    "America/Jujuy": "America/Argentina/Jujuy",
    "America/Louisville": "America/Kentucky/Louisville",
    "America/Mendoza": "America/Argentina/Mendoza",
    "Asia/Calcutta": "Asia/Kolkata",
    "Asia/Katmandu": "Asia/Kathmandu",
    "Asia/Rangoon": "Asia/Yangon",
    "Asia/Saigon": "Asia/Ho_Chi_Minh",
    "Atlantic/Faeroe": "Atlantic/Faroe",
    "Europe/Kiev": "Europe/Kyiv",
    "Pacific/Enderbury": "Pacific/Kanton",
    "Pacific/Ponape": "Pacific/Pohnpei",
    "Pacific/Truk": "Pacific/Chuuk",
}
_NOT_ZONES = frozenset({"Factory", "localtime", "posixrules"})  # files, not places


def _name(value: str) -> str:
    """One visible line, no links: names appear in email that carries our domain."""
    line = " ".join(value.split())
    lowered = line.lower()
    if strip_control_characters(line) != line or "://" in lowered or "www." in lowered:
        raise ValueError("not a name")
    return line


def _email(value: str) -> str:
    address = value.strip()
    domain = address.rpartition("@")[2]
    # ASCII only: the database folds case differently from Python (`İ` matches `i` there), which
    # would give one account several rate-limit buckets. Our mail adapters need ASCII anyway.
    dotted = "." in domain and not domain.startswith(".") and not domain.endswith(".")
    if not (address.isascii() and dotted and is_single_address(address)):
        raise ValueError("not an email address")
    return address


@cache
def _timezones() -> frozenset[str]:
    return frozenset(available_timezones()) - _NOT_ZONES


def _timezone(value: str) -> str:
    zone = LEGACY_TIMEZONES.get(value, value)
    if zone not in _timezones():
        raise ValueError("unknown time zone")
    return zone


Name = Annotated[
    str, AfterValidator(_name), StringConstraints(min_length=1, max_length=MAX_NAME_LENGTH)
]
EmailAddress = Annotated[
    str, StringConstraints(max_length=MAX_EMAIL_LENGTH), AfterValidator(_email)
]


class SignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    firm_name: Name
    full_name: Name
    email: EmailAddress
    password: SecretStr = Field(max_length=MAX_PASSWORD_INPUT)
    country: str = Field(pattern=r"^[A-Z]{2}$")
    timezone: Annotated[str, StringConstraints(max_length=64), AfterValidator(_timezone)]


class VerifyEmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")  # `new_token()`
    password: SecretStr = Field(max_length=MAX_PASSWORD_INPUT)


class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailAddress


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")  # `new_token()`
    new_password: SecretStr = Field(max_length=MAX_PASSWORD_INPUT)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailAddress
    password: SecretStr = Field(max_length=MAX_PASSWORD_INPUT)


class LoginResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mfa_enrolled: bool


class MeUser(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    email: str
    full_name: str


class MeFirm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str
    slug: str
    country: str
    timezone: str


class MeUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active_clients: int
    staff_users: int
    storage_bytes: int


class MeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user: MeUser
    firm: MeFirm
    role: MemberRole
    plan: PlanCode
    usage: MeUsage
    is_demo: bool


class MfaCodeRequest(BaseModel):
    """A TOTP or recovery code as typed. Its shape is checked where it is compared, so that a
    garbled guess counts like any other."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(max_length=64)


class MfaEnrollResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    otpauth_uri: str
    qr_svg: str  # a `data:` URI


class MfaVerifyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recovery_codes: list[str] | None  # only when MFA is first enabled
