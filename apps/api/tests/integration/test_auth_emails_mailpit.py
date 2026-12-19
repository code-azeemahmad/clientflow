"""Auth emails reach a real Mailpit through the Celery task (eager) and the SMTP adapter."""

import pytest

from app.modules.auth.emails import AuthEmailKind
from app.workers.tasks.emails import enqueue_auth_email
from tests.integration.conftest import Mailpit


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
