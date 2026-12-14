import secrets
import traceback

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core.config import Settings, SettingsError, get_settings

DB_PASSWORD = "db-pw-" + secrets.token_hex(8)
VALKEY_PASSWORD = "valkey-pw-" + secrets.token_hex(8)


def _valid_production_env() -> dict[str, str]:
    return {
        "APP_ENV": "production",
        "APP_BASE_URL": "https://app.clientflow.example",
        "SECRET_KEY": secrets.token_urlsafe(64),
        "FIELD_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "DATABASE_URL": f"postgresql+psycopg://clientflow_app:{DB_PASSWORD}@postgres/clientflow",
        "VALKEY_URL": f"redis://:{VALKEY_PASSWORD}@valkey:6379/0",
        "STORAGE_BACKEND": "s3compat",
        "S3_ENDPOINT_URL": "https://account.r2.cloudflarestorage.com",
        "S3_ACCESS_KEY_ID": "s3-access-" + secrets.token_hex(4),
        "S3_SECRET_ACCESS_KEY": "s3-secret-" + secrets.token_hex(8),
        "S3_BUCKET": "clientflow-docs",
        "SCANNER_BACKEND": "clamav",
        "CLAMD_HOST": "clamav",
        "EMAIL_BACKEND": "resend",
        "RESEND_API_KEY": "resend-" + secrets.token_hex(8),
        "EMAIL_FROM_DOMAIN": "mail.clientflow.example",
        "LLM_PROVIDER": "gemini",
        "GEMINI_API_KEY": "gemini-" + secrets.token_hex(8),
        "PADDLE_ENV": "sandbox",
        "PADDLE_API_KEY": "paddle-api-" + secrets.token_hex(8),
        "PADDLE_WEBHOOK_SECRET": "paddle-whsec-" + secrets.token_hex(8),
        "PADDLE_CLIENT_TOKEN": "paddle-client-" + secrets.token_hex(8),
        "PADDLE_PRICE_IDS": '{"solo:month": "pri_solo_m", "solo:year": "pri_solo_y"}',
    }


SECRET_VARS = (
    "SECRET_KEY",
    "FIELD_ENCRYPTION_KEY",
    "DATABASE_URL",
    "VALKEY_URL",
    "S3_SECRET_ACCESS_KEY",
    "RESEND_API_KEY",
    "GEMINI_API_KEY",
    "PADDLE_API_KEY",
    "PADDLE_WEBHOOK_SECRET",
)

PRODUCTION_REQUIRED_VARS = (
    "SECRET_KEY",
    "FIELD_ENCRYPTION_KEY",
    "DATABASE_URL",
    "VALKEY_URL",
    "RESEND_API_KEY",
    "EMAIL_FROM_DOMAIN",
    "GEMINI_API_KEY",
    "S3_ENDPOINT_URL",
    "S3_ACCESS_KEY_ID",
    "S3_SECRET_ACCESS_KEY",
    "S3_BUCKET",
    "CLAMD_HOST",
    "PADDLE_API_KEY",
    "PADDLE_WEBHOOK_SECRET",
    "PADDLE_CLIENT_TOKEN",
    "PADDLE_PRICE_IDS",
)


def _load(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> Settings:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return Settings()


def _error_text(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> str:
    with pytest.raises(ValidationError) as exc_info:
        _load(monkeypatch, env)
    return str(exc_info.value)


# --- local / test ---------------------------------------------------------------------------


@pytest.mark.parametrize("app_env", ["local", "test"])
def test_non_production_loads_with_only_app_env(
    monkeypatch: pytest.MonkeyPatch, app_env: str
) -> None:
    settings = _load(monkeypatch, {"APP_ENV": app_env})

    assert settings.app_env == app_env
    assert settings.storage_backend == "fake"
    assert settings.scanner_backend == "fake"
    assert settings.email_backend == "fake"
    assert settings.llm_provider == "fake"
    assert settings.database_url is None
    assert settings.valkey_url is None
    assert settings.demo_enabled is False


def test_app_env_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)

    with pytest.raises(ValidationError) as exc_info:
        Settings()

    assert "app_env" in str(exc_info.value).lower()


def test_unknown_app_env_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    text = _error_text(monkeypatch, {"APP_ENV": "staging"})

    assert "app_env" in text.lower()


def test_backend_without_its_settings_fails_outside_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _error_text(monkeypatch, {"APP_ENV": "local", "STORAGE_BACKEND": "s3compat"})

    for name in ("S3_ENDPOINT_URL", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "S3_BUCKET"):
        assert name in text


def test_smtp_backend_requires_host(monkeypatch: pytest.MonkeyPatch) -> None:
    text = _error_text(monkeypatch, {"APP_ENV": "local", "EMAIL_BACKEND": "smtp"})

    assert "SMTP_HOST" in text


def test_smtp_backend_loads_with_host(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {"APP_ENV": "local", "EMAIL_BACKEND": "smtp", "SMTP_HOST": "mailpit", "SMTP_PORT": "1025"}

    settings = _load(monkeypatch, env)

    assert settings.smtp_host == "mailpit"
    assert settings.smtp_port == 1025


def test_anthropic_provider_requires_key(monkeypatch: pytest.MonkeyPatch) -> None:
    text = _error_text(monkeypatch, {"APP_ENV": "local", "LLM_PROVIDER": "anthropic"})

    assert "ANTHROPIC_API_KEY" in text


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("AI_RATE_LIMIT", "ten"),
        ("AI_RATE_LIMIT", "10/d"),
        ("DEMO_MAX_ACTIVE", "0"),
        ("DEMO_PER_IP_DAILY", "-1"),
        ("CLAMD_PORT", "70000"),
        ("DATABASE_URL", "mysql://user:pw@db/x"),
        ("PADDLE_PRICE_IDS", "not-json"),
    ],
)
def test_invalid_values_are_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    text = _error_text(monkeypatch, {"APP_ENV": "local", name: value})

    assert name.lower() in text.lower()


def test_unknown_constructor_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(app_env="test", not_a_setting="x")  # type: ignore[call-arg]


# --- production -----------------------------------------------------------------------------


def test_valid_production_env_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _load(monkeypatch, _valid_production_env())

    assert settings.app_env == "production"
    assert settings.paddle_price_ids == {"solo:month": "pri_solo_m", "solo:year": "pri_solo_y"}
    assert settings.migrations_database_url is None
    assert settings.database_url is not None
    assert DB_PASSWORD in settings.database_url.get_secret_value()


@pytest.mark.parametrize("missing", PRODUCTION_REQUIRED_VARS)
def test_production_fails_when_a_required_var_is_missing(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    env = _valid_production_env()
    del env[missing]

    text = _error_text(monkeypatch, env)

    assert missing in text


def test_production_lists_every_missing_var_in_one_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _error_text(monkeypatch, {"APP_ENV": "production"})

    for name in ("SECRET_KEY", "FIELD_ENCRYPTION_KEY", "DATABASE_URL", "VALKEY_URL"):
        assert name in text


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("STORAGE_BACKEND", "fake"),
        ("SCANNER_BACKEND", "fake"),
        ("EMAIL_BACKEND", "fake"),
        ("LLM_PROVIDER", "fake"),
    ],
)
def test_production_refuses_fake_adapters(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    env = {**_valid_production_env(), name: value}

    text = _error_text(monkeypatch, env)

    assert name in text


def test_production_refuses_smtp_email(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {**_valid_production_env(), "EMAIL_BACKEND": "smtp", "SMTP_HOST": "mailpit"}

    text = _error_text(monkeypatch, env)

    assert "EMAIL_BACKEND" in text


def test_production_requires_https_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {**_valid_production_env(), "APP_BASE_URL": "http://app.clientflow.example"}

    text = _error_text(monkeypatch, env)

    assert "APP_BASE_URL" in text


def test_production_rejects_short_secret_key(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {**_valid_production_env(), "SECRET_KEY": "short-secret-value"}

    text = _error_text(monkeypatch, env)

    assert "SECRET_KEY" in text
    assert "short-secret-value" not in text


def test_production_rejects_invalid_fernet_key(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {**_valid_production_env(), "FIELD_ENCRYPTION_KEY": "not-a-fernet-key-value"}

    text = _error_text(monkeypatch, env)

    assert "FIELD_ENCRYPTION_KEY" in text
    assert "not-a-fernet-key-value" not in text


# --- secrets never leak ---------------------------------------------------------------------


def test_secrets_are_hidden_in_repr_and_str(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _valid_production_env()

    settings = _load(monkeypatch, env)

    rendered = repr(settings) + str(settings)
    for name in SECRET_VARS:
        assert env[name] not in rendered, name
    assert DB_PASSWORD not in rendered


def test_validation_errors_do_not_echo_input(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {
        **_valid_production_env(),
        "DATABASE_URL": f"mysql://clientflow_app:{DB_PASSWORD}@db/x",
        "DEMO_MAX_ACTIVE": "secret-looking-input",
        "APP_BASE_URL": "http://app.clientflow.example",
    }

    text = _error_text(monkeypatch, env)

    assert DB_PASSWORD not in text
    assert "secret-looking-input" not in text
    for name in SECRET_VARS:
        assert env[name] not in text, name


# --- get_settings ---------------------------------------------------------------------------


def test_get_settings_is_cached() -> None:
    assert get_settings() is get_settings()


def test_settings_are_immutable() -> None:
    settings = get_settings()

    with pytest.raises(ValidationError):
        settings.app_env = "production"  # type: ignore[misc]


# --- review follow-ups ----------------------------------------------------------------------


@pytest.mark.parametrize("name", PRODUCTION_REQUIRED_VARS)
@pytest.mark.parametrize("blank", ["", "   "])
def test_production_treats_blank_values_as_missing(
    monkeypatch: pytest.MonkeyPatch, name: str, blank: str
) -> None:
    env = {**_valid_production_env(), name: blank}

    text = _error_text(monkeypatch, env)

    # Rejected either by the "is required" check or by the field's own format validation.
    assert name.lower() in text.lower()


def test_production_rejects_empty_price_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {**_valid_production_env(), "PADDLE_PRICE_IDS": "{}"}

    text = _error_text(monkeypatch, env)

    assert "PADDLE_PRICE_IDS" in text


def test_blank_secret_passed_to_constructor_counts_as_missing() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(app_env="local", llm_provider="gemini", gemini_api_key="")  # type: ignore[arg-type]

    assert "GEMINI_API_KEY" in str(exc_info.value)


def test_production_error_lists_problems_of_every_kind(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {
        **_valid_production_env(),
        "SCANNER_BACKEND": "fake",
        "SECRET_KEY": "too-short",
        "APP_BASE_URL": "http://app.clientflow.example",
    }
    del env["VALKEY_URL"]

    text = _error_text(monkeypatch, env)

    for name in ("SCANNER_BACKEND", "SECRET_KEY", "APP_BASE_URL", "VALKEY_URL"):
        assert name in text


def test_secret_key_length_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    short = {**_valid_production_env(), "SECRET_KEY": "k" * 63}
    assert "SECRET_KEY" in _error_text(monkeypatch, short)

    exact = {**_valid_production_env(), "SECRET_KEY": "k" * 64}
    assert _load(monkeypatch, exact).secret_key is not None


def test_production_accepts_anthropic_with_key(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {
        **_valid_production_env(),
        "LLM_PROVIDER": "anthropic",
        "ANTHROPIC_API_KEY": "anthropic-" + secrets.token_hex(8),
    }

    assert _load(monkeypatch, env).llm_provider == "anthropic"


def test_production_allows_paddle_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    # Portfolio edition: billing runs against the Paddle sandbox even in production.
    assert _load(monkeypatch, _valid_production_env()).paddle_env == "sandbox"


@pytest.mark.parametrize("url", ["redis://valkey:6379/0", "rediss://valkey:6380/0"])
def test_valkey_url_accepts_redis_schemes(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    valkey_url = _load(monkeypatch, {"APP_ENV": "local", "VALKEY_URL": url}).valkey_url

    assert valkey_url is not None
    assert valkey_url.get_secret_value() == url


def test_valkey_url_rejects_other_schemes(monkeypatch: pytest.MonkeyPatch) -> None:
    text = _error_text(monkeypatch, {"APP_ENV": "local", "VALKEY_URL": "http://valkey:6379"})

    assert "valkey_url" in text.lower()


def test_production_may_receive_owner_dsn_for_migrate_container(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner_dsn = f"postgresql+psycopg://clientflow_owner:{DB_PASSWORD}@postgres/clientflow"
    env = {**_valid_production_env(), "MIGRATIONS_DATABASE_URL": owner_dsn}

    settings = _load(monkeypatch, env)

    assert settings.migrations_database_url is not None
    assert DB_PASSWORD not in repr(settings)


def test_production_rejects_owner_role_as_app_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    owner_dsn = f"postgresql+psycopg://clientflow_owner:{DB_PASSWORD}@postgres/clientflow"
    env = {**_valid_production_env(), "DATABASE_URL": owner_dsn}

    text = _error_text(monkeypatch, env)

    assert "DATABASE_URL" in text
    assert DB_PASSWORD not in text


def test_production_rejects_app_dsn_equal_to_migrations_dsn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = _valid_production_env()
    env["MIGRATIONS_DATABASE_URL"] = env["DATABASE_URL"]

    text = _error_text(monkeypatch, env)

    assert "MIGRATIONS_DATABASE_URL" in text


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_production_rejects_loopback_base_url(monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    env = {**_valid_production_env(), "APP_BASE_URL": f"https://{host}"}

    text = _error_text(monkeypatch, env)

    assert "APP_BASE_URL" in text


def test_production_requires_https_s3_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {**_valid_production_env(), "S3_ENDPOINT_URL": "http://minio:9000"}

    text = _error_text(monkeypatch, env)

    assert "S3_ENDPOINT_URL" in text


def test_get_settings_error_carries_no_secret_anywhere(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {
        **_valid_production_env(),
        "DATABASE_URL": f"mysql://clientflow_app:{DB_PASSWORD}@db/x",  # field-level error
    }
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(SettingsError) as exc_info:
        get_settings()

    error = exc_info.value
    rendered = "".join(traceback.format_exception(error)) + repr(error) + str(error)
    assert "DATABASE_URL" in str(error)
    assert error.__cause__ is None
    assert error.__context__ is None
    assert DB_PASSWORD not in rendered
    for name in SECRET_VARS:
        if name != "DATABASE_URL":
            assert env[name] not in rendered, name


def test_get_settings_error_lists_cross_field_problems(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")

    with pytest.raises(SettingsError) as exc_info:
        get_settings()

    assert "SECRET_KEY is required" in str(exc_info.value)
