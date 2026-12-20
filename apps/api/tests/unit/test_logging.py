import base64
import json
import logging
from dataclasses import dataclass, field

import pytest
import structlog
from pydantic import BaseModel

from app.core.logging import REDACTED, configure_logging, mask_email, scrub_sensitive, scrub_text


@pytest.mark.parametrize(
    "key",
    [
        "password",
        "new_password",
        "token",
        "portal_token",
        "Authorization",
        "cookie",
        "set_cookie",
        "csrf",
        "session",
        "api_key",
        "apikey",
        "secret_key",
        "presigned_url",
        "database_url",
        "totp_secret",
        "recovery_code",
    ],
)
def test_sensitive_keys_are_redacted(key: str) -> None:
    assert scrub_sensitive(None, "info", {key: "value"}) == {key: REDACTED}


def test_nested_values_are_scrubbed() -> None:
    event = {
        "event": "login_failed",
        "context": {"headers": {"Cookie": "cf_session=abc"}, "email": "jane.doe@example.com"},
        "items": [{"token": "t"}, "bob@example.org"],
    }

    assert scrub_sensitive(None, "info", event) == {
        "event": "login_failed",
        "context": {"headers": {"Cookie": REDACTED}, "email": "j***@example.com"},
        "items": [{"token": REDACTED}, "b***@example.org"],
    }


def test_harmless_keys_and_values_pass_through() -> None:
    event = {"event": "upload_scanned", "upload_id": "u1", "result": "clean", "size": 1024}

    assert scrub_sensitive(None, "info", event) == event


def test_deeply_nested_values_are_cut_off() -> None:
    deep: dict[str, object] = {"value": "x"}
    for _ in range(10):
        deep = {"inner": deep}

    assert REDACTED in json.dumps(scrub_sensitive(None, "info", {"deep": deep}))


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("jane.doe@example.com", "j***@example.com"),
        ("contact a@b.co or zed+x@mail.example.org", "contact a***@b.co or z***@mail.example.org"),
        ("no address here", "no address here"),
    ],
)
def test_mask_email(text: str, masked: str) -> None:
    assert mask_email(text) == masked


def test_configured_logger_writes_one_scrubbed_json_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging()

    with structlog.contextvars.bound_contextvars(request_id="req_test"):
        structlog.get_logger().info(
            "user_invited",
            email="ann@example.com",
            invite_token="t0k",  # noqa: S106
        )

    line = json.loads(capsys.readouterr().out)
    assert line["event"] == "user_invited"
    assert line["request_id"] == "req_test"
    assert line["level"] == "info"
    assert line["email"] == "a***@example.com"
    assert line["invite_token"] == REDACTED
    assert line["timestamp"].endswith("Z")


def test_exceptions_are_logged_without_local_variables(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()
    secret_local = "local-secret-value"  # noqa: S105

    try:
        raise ValueError("boom")
    except ValueError:
        structlog.get_logger().exception("failed")

    output = capsys.readouterr().out
    assert "ValueError: boom" in json.loads(output)["exception"]
    assert secret_local not in output


@pytest.mark.parametrize(
    "key",
    [
        "X-Api-Key",
        "x-api-key",
        "private-key",
        "credentials",
        "auth",
        "bearer",
        "jwt",
        "mfa_code",
        "pin",
        "refresh_token",
        "SigningKey.value",
        "accessToken",
    ],
)
def test_more_sensitive_key_spellings_are_redacted(key: str) -> None:
    assert scrub_sensitive(None, "info", {key: "value"}) == {key: REDACTED}


@pytest.mark.parametrize(
    "key", ["input_tokens", "passed", "footprint", "bypass", "author", "pinned", "spin", "keys"]
)
def test_keys_merely_containing_a_secret_word_are_kept(key: str) -> None:
    assert scrub_sensitive(None, "info", {key: "value"}) == {key: "value"}


@pytest.mark.parametrize(
    ("text", "scrubbed"),
    [
        (
            "PUT https://r2.example/bucket/key?X-Amz-Signature=abc&X-Amz-Credential=x failed",
            f"PUT https://r2.example/bucket/key?{REDACTED} failed",
        ),
        ("Authorization: Bearer eyJhbGci.x.y", f"Authorization: Bearer {REDACTED}"),
        ("login password=hunter2 rejected", f"login password={REDACTED} rejected"),
        ("api_key: sk-123 used", f"api_key: {REDACTED} used"),
        (
            "postgresql+psycopg://app:s3cret@db:5432/x",
            f"postgresql+psycopg://app:{REDACTED}@db:5432/x",
        ),
        (
            "{'type': 'missing', 'input': 'secretvalue'}",
            f"{{'type': 'missing', 'input': '{REDACTED}'}}",
        ),
        ("[input_value='abc', input_type=str]", f"[input_value='{REDACTED}', input_type=str]"),
        ("exit status code: 500", "exit status code: 500"),
    ],
)
def test_secrets_in_free_text_are_redacted(text: str, scrubbed: str) -> None:
    assert scrub_text(text) == scrubbed


def test_event_string_itself_is_scrubbed() -> None:
    event = {"event": "sent link https://x.example/p?token=abc to bob@example.org"}

    assert scrub_sensitive(None, "info", event) == {
        "event": f"sent link https://x.example/p?{REDACTED} to b***@example.org"
    }


@dataclass
class _Invite:
    token: str
    email: str


class _Login(BaseModel):
    password: str
    email: str


def test_models_and_dataclasses_are_scrubbed_field_by_field() -> None:
    event = {
        "invite": _Invite("t0k", "ann@example.com"),
        "login": _Login(password="p", email="b@x.io"),  # noqa: S106
    }

    assert scrub_sensitive(None, "info", event) == {
        "invite": {"token": REDACTED, "email": "a***@example.com"},
        "login": {"password": REDACTED, "email": "b***@x.io"},
    }


def test_dataclass_fields_hidden_from_repr_stay_out_of_logs() -> None:
    @dataclass
    class File:
        size: int
        data: bytes = field(repr=False)

    event = {"file": File(3, b"abc"), "files": [File(3, b"abc")]}

    assert scrub_sensitive(None, "info", event) == {"file": {"size": 3}, "files": [{"size": 3}]}


def test_unknown_objects_become_scrubbed_text() -> None:
    class Opaque:
        def __str__(self) -> str:
            return "Opaque(secret=abc)"

    assert scrub_sensitive(None, "info", {"thing": Opaque()}) == {
        "thing": f"Opaque(secret={REDACTED})"
    }


def test_sensitive_mapping_keys_inside_values_are_masked() -> None:
    event = {"recipients": {"jane@example.com": "sent"}}

    assert scrub_sensitive(None, "info", event) == {"recipients": {"j***@example.com": "sent"}}


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("_jane@example.com", "_***@example.com"),
        ("jürgen@exämple.de", "j***@exämple.de"),
        ("jane%40example.com", "j***%40example.com"),
    ],
)
def test_mask_email_edge_cases(text: str, masked: str) -> None:
    assert mask_email(text) == masked


def test_stdlib_loggers_write_scrubbed_json(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()

    logging.getLogger("uvicorn.error").info("Started for %s", "bob@example.org")
    logging.getLogger("sqlalchemy.engine").warning("retry token=abc")

    first, second = (json.loads(line) for line in capsys.readouterr().out.splitlines())
    assert first == first | {"event": "Started for b***@example.org", "logger": "uvicorn.error"}
    assert second["event"] == f"retry token={REDACTED}"
    assert second["level"] == "warning"


def test_stdlib_exceptions_are_json_and_scrubbed(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()

    try:
        raise RuntimeError("GET https://r2.example/o?X-Amz-Signature=abc")
    except RuntimeError:
        logging.getLogger("app.test").exception("upload failed")

    line = json.loads(capsys.readouterr().out)
    assert "RuntimeError" in line["exception"]
    assert "X-Amz-Signature" not in line["exception"]


def test_configure_logging_is_idempotent(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()
    configure_logging()

    logging.getLogger("app.test").warning("once")

    assert len(capsys.readouterr().out.splitlines()) == 1


def test_uvicorn_access_lines_are_dropped(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()

    logging.getLogger("uvicorn.access").info('GET /p?token=abc HTTP/1.1" 200')

    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    "text",
    [
        "http://localhost:3000/invite/{token}",
        "body: ['member_invite', 'x', {{'link': 'https://app.example/p/{token}'}}]",
    ],
)
def test_redacts_single_use_tokens_in_url_paths(text: str) -> None:
    # The shape of `new_token()`, built here so no token-like literal sits in the repo.
    token = base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")

    assert token not in scrub_text(text.format(token=token))


@pytest.mark.parametrize(
    "value",
    [
        "test_every_tenant_table_has_rls_enabled_and",  # 43 characters, one case
        "req_0199c0de7a3b7c4d8e9f0a1b2c3d4e5f",
        "0199c0de-7a3b-7c4d-8e9f-0a1b2c3d4e5f",
        "A" * 20 + "a" * 30,  # longer than a token
    ],
)
def test_keeps_identifiers_that_are_not_tokens(value: str) -> None:
    assert scrub_text(value) == value


def test_the_pdf_reader_cannot_log_what_it_reads(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()

    logging.getLogger("pypdf._reader").error("Unknown destination: Jane Smith, account 12345678")

    assert capsys.readouterr().out == ""
