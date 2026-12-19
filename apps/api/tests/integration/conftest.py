"""Fixtures shared by integration tests: a real Mailpit."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import HttpWaitStrategy

from app.core.config import get_settings
from app.workers.celery_app import celery_app

MAILPIT_IMAGE = "axllent/mailpit:v1.35.1"  # same as compose.dev.yml
SMTP_PORT, HTTP_PORT = 1025, 8025


@dataclass(frozen=True)
class Mailpit:
    host: str
    smtp_port: int
    api: str

    def messages(self) -> list[dict[str, Any]]:
        """Full messages, as Mailpit parsed them."""
        summaries = httpx.get(f"{self.api}/messages").raise_for_status().json()["messages"]
        return [
            httpx.get(f"{self.api}/message/{item['ID']}").raise_for_status().json()
            for item in summaries
        ]

    def clear(self) -> None:
        httpx.delete(f"{self.api}/messages").raise_for_status()


@pytest.fixture(scope="module")
def mailpit_server() -> Iterator[Mailpit]:
    container = (
        DockerContainer(MAILPIT_IMAGE)
        .with_exposed_ports(SMTP_PORT, HTTP_PORT)
        .waiting_for(HttpWaitStrategy(HTTP_PORT, "/readyz").for_status_code(200))
    )
    with container:
        host = container.get_container_host_ip()
        yield Mailpit(
            host=host,
            smtp_port=int(container.get_exposed_port(SMTP_PORT)),
            api=f"http://{host}:{container.get_exposed_port(HTTP_PORT)}/api/v1",
        )


@pytest.fixture
def mailpit(mailpit_server: Mailpit, monkeypatch: pytest.MonkeyPatch) -> Mailpit:
    """An empty Mailpit, with the app configured to send to it and tasks run eagerly."""
    monkeypatch.setenv("EMAIL_BACKEND", "smtp")
    monkeypatch.setenv("SMTP_HOST", mailpit_server.host)
    monkeypatch.setenv("SMTP_PORT", str(mailpit_server.smtp_port))
    get_settings.cache_clear()
    monkeypatch.setitem(celery_app.conf, "task_always_eager", True)
    monkeypatch.setitem(celery_app.conf, "task_eager_propagates", True)
    mailpit_server.clear()
    return mailpit_server
