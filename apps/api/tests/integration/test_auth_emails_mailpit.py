"""Auth emails reach a real Mailpit through the Celery task (eager) and the SMTP adapter."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import HttpWaitStrategy

from app.core.config import get_settings
from app.modules.auth.emails import AuthEmailKind
from app.workers.celery_app import celery_app
from app.workers.tasks.emails import enqueue_auth_email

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


@pytest.mark.parametrize(
    ("kind", "context", "subject"),
    [
        (AuthEmailKind.VERIFY_EMAIL, {}, "Confirm your email for ClientFlow"),
        (AuthEmailKind.RESET_PASSWORD, {}, "Reset your ClientFlow password"),
        (AuthEmailKind.ACCOUNT_EXISTS, {}, "You already have a ClientFlow account"),
        (
            AuthEmailKind.MEMBER_INVITE,
            {"firm_name": "Müller & Sons", "inviter_name": "Zoë Jones"},
            "Zoë Jones invited you to Müller & Sons on ClientFlow",
        ),
    ],
)
def test_auth_email_arrives_in_mailpit(
    mailpit: Mailpit, kind: AuthEmailKind, context: dict[str, str], subject: str
) -> None:
    link = f"http://localhost:3000/{kind.value}?token=Ab3_-{'x' * 40}&n=1"

    enqueue_auth_email(kind, "jane@example.com", context | {"link": link})

    [message] = mailpit.messages()
    assert message["Subject"] == subject
    assert [to["Address"] for to in message["To"]] == ["jane@example.com"]
    assert message["From"] == {"Name": "ClientFlow", "Address": "no-reply@clientflow.local"}
    # The link survives transfer encoding and line wrapping intact.
    assert link in message["Text"]
    assert link.replace("&", "&amp;") in message["HTML"]
