import secrets

import pytest

from app.core.config import Settings, SettingsError
from app.main import create_app


def test_create_app_fails_fast_in_production_without_required_vars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")

    with pytest.raises(SettingsError) as exc_info:
        create_app()

    assert "SECRET_KEY" in str(exc_info.value)


def test_create_app_exposes_settings_on_state() -> None:
    settings = Settings(app_env="test")

    app = create_app(settings)

    assert app.state.settings is settings


def test_create_app_reads_environment_by_default() -> None:
    app = create_app()

    assert app.state.settings.app_env == "test"


def test_openapi_schema_contains_no_setting_values() -> None:
    probe = "openapi-probe-" + secrets.token_hex(8)
    settings = Settings(
        app_env="test",
        secret_key=probe,  # type: ignore[arg-type]
        database_url=f"postgresql+psycopg://clientflow_app:{probe}@db/x",  # type: ignore[arg-type]
    )

    schema_text = str(create_app(settings).openapi())

    assert probe not in schema_text
