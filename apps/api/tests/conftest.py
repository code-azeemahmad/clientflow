import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

# `app.main` builds the module-level ASGI app at import time, which reads settings. Force the
# test environment before any test module imports it, whatever the developer's shell exports.
os.environ["APP_ENV"] = "test"


@pytest.fixture(autouse=True)
def isolated_settings_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run every test with only `APP_ENV=test` set among the settings variables."""
    from app.core.config import Settings, get_settings  # noqa: PLC0415

    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client() -> Iterator[TestClient]:
    """An HTTP client against a fresh app instance (no shared state between tests)."""
    from app.main import create_app  # noqa: PLC0415

    with TestClient(create_app()) as test_client:
        yield test_client
