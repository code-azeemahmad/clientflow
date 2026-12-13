from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def client() -> Iterator[TestClient]:
    """An HTTP client against a fresh app instance (no shared state between tests)."""
    with TestClient(create_app()) as test_client:
        yield test_client
