"""Typed application settings, read from environment variables.

Every variable is documented in `apps/api/.env.example` and `docs/deployment.md` §3.
`APP_ENV` is required. In `production` the app refuses to start unless every variable it
needs is present and no fake adapter is selected, so a misconfigured deploy fails at boot
instead of at the first request. Secrets are `SecretStr` and validation errors never echo
input values (`hide_input_in_errors`), so a bad value cannot leak through logs.
"""

import json
from functools import lru_cache
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import (
    Field,
    HttpUrl,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

AppEnv = Literal["local", "test", "production"]

MIN_SECRET_KEY_LENGTH = 64
POSTGRES_DSN_PREFIX = "postgresql+psycopg://"
VALKEY_URL_PREFIXES = ("redis://", "rediss://")
MAX_PORT = 65535
# Table owner (FORCE RLS applies, but it can ALTER/DROP): only Alembic may connect as it.
OWNER_DB_ROLE = "clientflow_owner"
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})

Port = Annotated[int, Field(ge=1, le=MAX_PORT)]


class Settings(BaseSettings):
    """All runtime configuration of the API, web workers and Celery processes."""

    model_config = SettingsConfigDict(
        case_sensitive=False,
        env_ignore_empty=True,  # `VAR=` (e.g. compose `${VAR:-}`) counts as unset
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
    )

    # Core
    app_env: AppEnv
    app_base_url: HttpUrl = HttpUrl("http://localhost:3000")
    secret_key: SecretStr | None = None
    field_encryption_key: SecretStr | None = None

    # Database and Valkey (URLs can carry passwords, hence SecretStr)
    database_url: SecretStr | None = None
    migrations_database_url: SecretStr | None = None
    valkey_url: SecretStr | None = None

    # Object storage
    storage_backend: Literal["fake", "s3compat"] = "fake"
    s3_endpoint_url: HttpUrl | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: SecretStr | None = None
    s3_bucket: str | None = None

    # Malware scanner
    scanner_backend: Literal["fake", "clamav"] = "fake"
    clamd_host: str | None = None
    clamd_port: Port = 3310

    # Email
    email_backend: Literal["fake", "smtp", "resend"] = "fake"
    smtp_host: str | None = None
    smtp_port: Port = 1025
    resend_api_key: SecretStr | None = None
    email_from_domain: str | None = None

    # AI validation (see docs/ai-validation.md §5)
    llm_provider: Literal["fake", "gemini", "anthropic"] = "fake"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-2.5-flash-lite"
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str | None = None  # model id to verify when the comparison is built
    ai_rate_limit: str = Field(default="10/m", pattern=r"^[1-9]\d*/[smh]$")

    # Billing (Paddle). Price ids: JSON object {"<plan>:<interval>": "pri_..."}
    paddle_env: Literal["sandbox", "production"] = "sandbox"
    paddle_api_key: SecretStr | None = None
    paddle_webhook_secret: SecretStr | None = None
    paddle_client_token: str | None = None
    paddle_price_ids: Annotated[dict[str, str] | None, NoDecode] = None

    # Observability
    sentry_dsn_api: SecretStr | None = None

    # Public demo (FR-DEMO-02)
    demo_enabled: bool = False
    demo_max_active: int = Field(default=200, ge=1)
    demo_per_ip_daily: int = Field(default=5, ge=1)

    @field_validator("database_url", "migrations_database_url")
    @classmethod
    def _check_postgres_dsn(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().startswith(POSTGRES_DSN_PREFIX):
            raise ValueError(f"must start with {POSTGRES_DSN_PREFIX}")
        return value

    @field_validator("valkey_url")
    @classmethod
    def _check_valkey_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().startswith(VALKEY_URL_PREFIXES):
            raise ValueError("must start with redis:// or rediss://")
        return value

    @field_validator("paddle_price_ids", mode="before")
    @classmethod
    def _parse_price_ids(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            raise ValueError('must be a JSON object like {"solo:month": "pri_..."}') from None

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        problems = self._backend_problems()
        if self.app_env == "production":
            problems += self._production_problems()
        if problems:
            raise ValueError("invalid settings: " + "; ".join(problems))
        return self

    def _backend_problems(self) -> list[str]:
        """Each selected adapter needs its own variables, in every environment."""
        required: dict[str, object] = {}
        if self.storage_backend == "s3compat":
            required |= {
                "S3_ENDPOINT_URL": self.s3_endpoint_url,
                "S3_ACCESS_KEY_ID": self.s3_access_key_id,
                "S3_SECRET_ACCESS_KEY": self.s3_secret_access_key,
                "S3_BUCKET": self.s3_bucket,
            }
        if self.scanner_backend == "clamav":
            required["CLAMD_HOST"] = self.clamd_host
        if self.email_backend == "smtp":
            required["SMTP_HOST"] = self.smtp_host
        if self.email_backend == "resend":
            required |= {
                "RESEND_API_KEY": self.resend_api_key,
                "EMAIL_FROM_DOMAIN": self.email_from_domain,
            }
        if self.llm_provider == "gemini":
            required["GEMINI_API_KEY"] = self.gemini_api_key
        if self.llm_provider == "anthropic":
            required["ANTHROPIC_API_KEY"] = self.anthropic_api_key
        return _missing(required)

    def _production_problems(self) -> list[str]:
        problems = _missing(
            {
                "SECRET_KEY": self.secret_key,
                "FIELD_ENCRYPTION_KEY": self.field_encryption_key,
                "DATABASE_URL": self.database_url,
                "VALKEY_URL": self.valkey_url,
                "PADDLE_API_KEY": self.paddle_api_key,
                "PADDLE_WEBHOOK_SECRET": self.paddle_webhook_secret,
                "PADDLE_CLIENT_TOKEN": self.paddle_client_token,
                "PADDLE_PRICE_IDS": self.paddle_price_ids,
            }
        )
        fakes = {
            "STORAGE_BACKEND": self.storage_backend,
            "SCANNER_BACKEND": self.scanner_backend,
            "EMAIL_BACKEND": self.email_backend,
            "LLM_PROVIDER": self.llm_provider,
        }
        problems += [
            f"{name} must not be 'fake' in production"
            for name, value in fakes.items()
            if value == "fake"
        ]
        if self.email_backend == "smtp":
            problems.append("EMAIL_BACKEND must be 'resend' in production")
        problems += self._url_problems()
        problems += self._secret_strength_problems()
        return problems

    def _url_problems(self) -> list[str]:
        """Production URLs: public https origins, and the app never connects as the owner."""
        problems: list[str] = []
        if self.app_base_url.scheme != "https":
            problems.append("APP_BASE_URL must use https in production")
        if self.app_base_url.host in LOOPBACK_HOSTS:
            problems.append("APP_BASE_URL must not point to localhost in production")
        if self.s3_endpoint_url is not None and self.s3_endpoint_url.scheme != "https":
            problems.append("S3_ENDPOINT_URL must use https in production")
        if self.database_url is not None:
            dsn = self.database_url.get_secret_value()
            if urlsplit(dsn).username == OWNER_DB_ROLE:
                problems.append(f"DATABASE_URL must not use the {OWNER_DB_ROLE} role")
            if self.migrations_database_url is not None and (
                dsn == self.migrations_database_url.get_secret_value()
            ):
                problems.append("DATABASE_URL must differ from MIGRATIONS_DATABASE_URL")
        return problems

    def _secret_strength_problems(self) -> list[str]:
        """Checks on secret values; messages never include the value itself."""
        problems: list[str] = []
        if (
            self.secret_key is not None
            and len(self.secret_key.get_secret_value()) < MIN_SECRET_KEY_LENGTH
        ):
            problems.append(f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters")
        if self.field_encryption_key is not None and not _is_fernet_key(
            self.field_encryption_key.get_secret_value()
        ):
            problems.append("FIELD_ENCRYPTION_KEY must be a valid Fernet key")
        return problems


def _missing(required: dict[str, object]) -> list[str]:
    return [f"{name} is required" for name, value in required.items() if _is_blank(value)]


def _is_blank(value: object) -> bool:
    """None, empty or whitespace-only strings and secrets, and empty mappings count as unset."""
    if isinstance(value, SecretStr):
        value = value.get_secret_value()
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, dict):
        return not value
    return value is None


def _is_fernet_key(key: str) -> bool:
    try:
        Fernet(key)
    except ValueError:  # also covers binascii.Error from bad base64
        return False
    return True


class SettingsError(RuntimeError):
    """Invalid configuration. The message names variables only and chains no exception.

    `ValidationError.errors()`/`.json()` (and the validators' local variables) hold the raw
    environment, secrets included, so the original error must never reach a log or Sentry.
    """


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load settings once per process. Raises `SettingsError` on invalid configuration."""
    try:
        return Settings()  # required fields come from the environment
    except ValidationError as exc:
        problems = _describe(exc)
    # Raised outside the except block so neither __cause__ nor __context__ holds the input.
    raise SettingsError("invalid configuration: " + "; ".join(problems))


def _describe(exc: ValidationError) -> list[str]:
    errors = exc.errors(include_input=False, include_context=False, include_url=False)
    return [
        f"{'.'.join(str(part) for part in error['loc']).upper() or 'SETTINGS'}: {error['msg']}"
        for error in errors
    ]
