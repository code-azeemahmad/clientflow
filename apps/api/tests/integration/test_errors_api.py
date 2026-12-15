"""RFC 9457 problem responses and request-id propagation (docs/api.md §2)."""

import json
from collections.abc import Iterator
from typing import Any

import pytest
import structlog
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    CsrfFailedError,
    FieldError,
    ForbiddenError,
    MfaRequiredError,
    NotFoundError,
    PlanLimitExceededError,
    RateLimitedError,
    UnauthenticatedError,
    UpstreamUnavailableError,
    ValidationFailedError,
)
from app.core.request_context import current_request_id
from app.main import create_app
from tests.support import with_csrf

BASE_URL = "https://app.clientflow.example"
SECRET_IN_EXCEPTION = "db-password-in-exception-text"  # noqa: S105
PROBLEM_KEYS = {"type", "title", "status", "code", "detail", "request_id"}


class CreateThing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=5)
    count: int


class RenameThing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=50)

    @field_validator("name")
    @classmethod
    def _no_digits(cls, value: str) -> str:
        if any(char.isdigit() for char in value):
            raise ValueError(f"{value!r} contains digits")  # echoes input: must not reach client
        return value


def _raise_not_found() -> None:
    raise NotFoundError


def _raise_validation_failed() -> None:
    raise ValidationFailedError(
        [FieldError(field="due_date", code="must_not_be_past", message="Due date is past.")]
    )


def _raise_plan_limit() -> None:
    raise PlanLimitExceededError(limit=25, detail="Your plan allows 25 active clients.")


def _raise_rate_limited() -> None:
    raise RateLimitedError(retry_after_seconds=42)


def _raise_conflict() -> None:
    raise ConflictError


def _raise_upstream() -> None:
    raise UpstreamUnavailableError


def _raise_unexpected() -> None:
    raise RuntimeError(SECRET_IN_EXCEPTION)


def _raise_unauthenticated() -> None:
    raise UnauthenticatedError


def _raise_mfa_required() -> None:
    raise MfaRequiredError


def _raise_csrf() -> None:
    raise CsrfFailedError


def _raise_forbidden() -> None:
    raise ForbiddenError


def _raise_teapot() -> None:
    raise HTTPException(status_code=418)


def _raise_nonstandard() -> None:
    raise HTTPException(status_code=499)


def _raise_bad_gateway() -> None:
    raise HTTPException(status_code=502)


def _log_inside() -> dict[str, str]:
    structlog.get_logger().info("inside_endpoint")
    return {"request_id": current_request_id()}


def _stream_then_fail() -> StreamingResponse:
    def chunks() -> Iterator[bytes]:
        yield b"first"
        raise RuntimeError(SECRET_IN_EXCEPTION)

    return StreamingResponse(chunks(), media_type="text/plain")


def _rename_thing(payload: RenameThing) -> dict[str, str]:
    return {"name": payload.name}


def _create_thing(payload: CreateThing) -> dict[str, str]:
    return {"name": payload.name}


def _build_app() -> FastAPI:
    app = create_app(Settings(app_env="test", app_base_url=BASE_URL))  # type: ignore[arg-type]
    for path, endpoint in {
        "not-found": _raise_not_found,
        "validation": _raise_validation_failed,
        "plan-limit": _raise_plan_limit,
        "rate-limited": _raise_rate_limited,
        "conflict": _raise_conflict,
        "upstream": _raise_upstream,
        "boom": _raise_unexpected,
        "unauthenticated": _raise_unauthenticated,
        "mfa": _raise_mfa_required,
        "csrf": _raise_csrf,
        "forbidden": _raise_forbidden,
        "teapot": _raise_teapot,
        "nonstandard": _raise_nonstandard,
        "bad-gateway": _raise_bad_gateway,
        "log-inside": _log_inside,
        "stream": _stream_then_fail,
    }.items():
        app.add_api_route(f"/api/v1/_test/{path}", endpoint, methods=["GET"])
    app.add_api_route("/api/v1/_test/things", _create_thing, methods=["POST"])
    app.add_api_route("/api/v1/_test/rename", _rename_thing, methods=["POST"])
    return app


@pytest.fixture
def api() -> Iterator[TestClient]:
    with TestClient(_build_app(), raise_server_exceptions=True) as test_client:
        yield with_csrf(test_client)


def _assert_problem(response: Response, status: int, code: str) -> dict[str, Any]:
    body: dict[str, Any] = response.json()
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    assert body.keys() >= PROBLEM_KEYS
    assert body["status"] == status
    assert body["code"] == code
    assert body["type"] == f"{BASE_URL}/errors/{code}"
    assert body["request_id"] == response.headers["x-request-id"]
    return body


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("not-found", 404, "not_found"),
        ("conflict", 409, "conflict"),
        ("upstream", 503, "upstream_unavailable"),
        ("unauthenticated", 401, "unauthenticated"),
        ("mfa", 401, "mfa_required"),
        ("csrf", 403, "csrf_failed"),
        ("forbidden", 403, "forbidden"),
    ],
)
def test_domain_errors_become_problems(api: TestClient, path: str, status: int, code: str) -> None:
    _assert_problem(api.get(f"/api/v1/_test/{path}"), status, code)


def test_validation_failed_lists_field_errors(api: TestClient) -> None:
    body = _assert_problem(api.get("/api/v1/_test/validation"), 422, "validation_failed")

    assert body["errors"] == [
        {"field": "due_date", "code": "must_not_be_past", "message": "Due date is past."}
    ]


def test_plan_limit_includes_limit(api: TestClient) -> None:
    body = _assert_problem(api.get("/api/v1/_test/plan-limit"), 402, "plan_limit_exceeded")

    assert body["limit"] == 25
    assert body["detail"] == "Your plan allows 25 active clients."


def test_rate_limited_sets_retry_after(api: TestClient) -> None:
    response = api.get("/api/v1/_test/rate-limited")

    _assert_problem(response, 429, "rate_limited")
    assert response.headers["retry-after"] == "42"


def test_request_validation_uses_problem_shape_without_echoing_input(api: TestClient) -> None:
    secret_input = "s3cr3t-too-long-name"  # noqa: S105

    response = api.post("/api/v1/_test/things", json={"name": secret_input, "extra": "x"})

    body = _assert_problem(response, 422, "validation_failed")
    fields = {(error["field"], error["code"]) for error in body["errors"]}
    assert fields == {
        ("name", "string_too_long"),
        ("count", "missing"),
        ("extra", "extra_forbidden"),
    }
    assert secret_input not in response.text


def test_custom_validator_message_is_not_echoed(api: TestClient) -> None:
    response = api.post("/api/v1/_test/rename", json={"name": "client-4711-secret"})

    body = _assert_problem(response, 422, "validation_failed")
    assert body["errors"] == [{"field": "name", "code": "value_error", "message": "Invalid value."}]
    assert "4711" not in response.text


def test_malformed_json_body_is_a_validation_problem(api: TestClient) -> None:
    response = api.post(
        "/api/v1/_test/things", content=b"{not json", headers={"content-type": "application/json"}
    )

    _assert_problem(response, 422, "validation_failed")


def test_unknown_route_is_not_found(api: TestClient) -> None:
    _assert_problem(api.get("/api/v1/does-not-exist"), 404, "not_found")


def test_wrong_method_is_method_not_allowed_with_allow_header(api: TestClient) -> None:
    response = api.delete("/api/v1/healthz")

    _assert_problem(response, 405, "method_not_allowed")
    assert response.headers["allow"] == "GET"


def test_wrong_method_on_any_route_is_a_problem_with_request_id(api: TestClient) -> None:
    response = api.options("/api/v1/_test/things")

    _assert_problem(response, 405, "method_not_allowed")


@pytest.mark.parametrize(
    ("path", "status"),
    [("teapot", 418), ("nonstandard", 400), ("bad-gateway", 502)],
)
def test_other_http_exceptions_fall_back_to_http_error(
    api: TestClient, path: str, status: int
) -> None:
    _assert_problem(api.get(f"/api/v1/_test/{path}"), status, "http_error")


def test_server_side_http_exceptions_are_logged(
    api: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    api.get("/api/v1/_test/bad-gateway")

    error = next(e for e in _log_events(capsys) if e["event"] == "http_error")
    assert error["status"] == 502
    assert error["level"] == "error"


def test_unexpected_exception_is_a_generic_500_with_request_id(
    api: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    response = api.get("/api/v1/_test/boom", headers={"X-Request-ID": "upstream-id-123"})

    body = _assert_problem(response, 500, "internal_error")
    assert body["request_id"] == "upstream-id-123"
    assert SECRET_IN_EXCEPTION not in response.text
    events = _log_events(capsys)
    error_event = next(event for event in events if event["event"] == "unhandled_error")
    assert error_event["request_id"] == "upstream-id-123"
    assert "RuntimeError" in error_event["exception"]


# --- request id -------------------------------------------------------------------------------


def test_request_id_is_generated_when_absent(api: TestClient) -> None:
    request_id = api.get("/api/v1/healthz").headers["x-request-id"]

    assert request_id.startswith("req_")
    assert len(request_id) == len("req_") + 32


def test_valid_incoming_request_id_is_kept(api: TestClient) -> None:
    response = api.get("/api/v1/healthz", headers={"X-Request-ID": "nginx-abc123def456"})

    assert response.headers["x-request-id"] == "nginx-abc123def456"


@pytest.mark.parametrize(
    "incoming", ["short", "x" * 129, "has space inside", 'quote"inject', "line\\nbreak"]
)
def test_invalid_incoming_request_id_is_replaced(api: TestClient, incoming: str) -> None:
    response = api.get("/api/v1/healthz", headers={"X-Request-ID": incoming})

    assert response.headers["x-request-id"].startswith("req_")


def test_request_id_reaches_logs_and_code_inside_sync_endpoints(
    api: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    response = api.get("/api/v1/_test/log-inside", headers={"X-Request-ID": "trace-inside-01"})

    assert response.json() == {"request_id": "trace-inside-01"}
    inside = next(e for e in _log_events(capsys) if e["event"] == "inside_endpoint")
    assert inside["request_id"] == "trace-inside-01"


def test_request_id_is_reset_after_the_request(api: TestClient) -> None:
    api.get("/api/v1/healthz", headers={"X-Request-ID": "trace-reset-0001"})

    assert current_request_id() == "-"


def test_each_request_gets_its_own_id(api: TestClient) -> None:
    first = api.get("/api/v1/healthz").headers["x-request-id"]
    second = api.get("/api/v1/healthz").headers["x-request-id"]

    assert first != second


# --- access log -------------------------------------------------------------------------------


def test_request_finished_is_logged_without_query_string(
    api: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    response = api.get("/api/v1/_test/not-found?token=abc123secret")

    finished = next(e for e in _log_events(capsys) if e["event"] == "request_finished")
    assert finished["request_id"] == response.headers["x-request-id"]
    assert finished["path"] == "/api/v1/_test/not-found"
    assert finished["status"] == 404
    assert finished["method"] == "GET"
    assert finished["aborted"] is False
    assert "abc123secret" not in json.dumps(finished)


def test_failure_after_response_started_is_logged_as_aborted(
    api: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(RuntimeError):
        api.get("/api/v1/_test/stream")

    events = _log_events(capsys)
    assert any(e["event"] == "unhandled_error" for e in events)
    finished = next(e for e in events if e["event"] == "request_finished")
    assert finished["status"] == 200
    assert finished["aborted"] is True


def test_health_probe_is_not_access_logged(
    api: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    api.get("/api/v1/healthz")

    assert not any(e["event"] == "request_finished" for e in _log_events(capsys))


# --- production ---------------------------------------------------------------------------------


def test_docs_and_live_schema_are_disabled_in_production() -> None:
    settings = Settings.model_construct(app_env="production", app_base_url=BASE_URL)
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/docs").status_code == 404
        assert client.get("/api/openapi.json").status_code == 404


def test_openapi_documents_problem_responses() -> None:
    schema = _build_app().openapi()

    responses = schema["paths"]["/api/v1/healthz"]["get"]["responses"]
    for status in ("422", "500"):
        content = responses[status]["content"]
        assert content.keys() == {"application/problem+json"}
        assert content["application/problem+json"]["schema"]["$ref"].endswith("/Problem")
    assert "HTTPValidationError" not in schema.get("components", {}).get("schemas", {})


def _log_events(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")
    ]
