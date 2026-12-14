"""/readyz and /metrics (docs/api.md §4, architecture.md §11)."""

import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

from app.core.config import Settings
from app.core.errors import UpstreamUnavailableError
from app.core.metrics import (
    ABORTED_STATUS,
    MULTIPROC_ENV,
    UNMATCHED_ROUTE,
    metrics_payload,
)
from app.core.request_context import current_request_id
from app.main import create_app
from tests.support import API_ROOT

BASE_URL = "https://app.clientflow.example"
UNREACHABLE_VALKEY = "redis://127.0.0.1:1/0"  # nothing listens on port 1


def get_item(item_id: str) -> dict[str, str]:
    return {"id": item_id}


def fail_upstream() -> None:
    raise UpstreamUnavailableError


def explode() -> None:
    raise RuntimeError("boom")


def stream_then_fail() -> StreamingResponse:
    def chunks() -> Iterator[bytes]:
        yield b"first"
        raise RuntimeError("boom mid-stream")

    return StreamingResponse(chunks(), media_type="text/plain")


def _build_app() -> FastAPI:
    app = create_app(Settings(app_env="test", app_base_url=BASE_URL))  # type: ignore[arg-type]
    app.add_api_route("/api/v1/_test/items/{item_id}", get_item, methods=["GET"])
    app.add_api_route("/api/v1/_test/upstream", fail_upstream, methods=["GET"])
    app.add_api_route("/api/v1/_test/explode", explode, methods=["GET"])
    app.add_api_route("/api/v1/_test/stream", stream_then_fail, methods=["GET"])
    return app


@pytest.fixture
def api() -> Iterator[TestClient]:
    with TestClient(_build_app(), raise_server_exceptions=False) as client:
        yield client


def _log_events(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    lines = capsys.readouterr().out.splitlines()
    return [json.loads(line) for line in lines if line.startswith("{")]


def _sample(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


# --- /readyz ----------------------------------------------------------------------------------


@pytest.mark.usefixtures("migrated_app", "valkey_client")
def test_readyz_is_ok_when_database_and_valkey_answer(api: TestClient) -> None:
    response = api.get("/api/v1/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "valkey": "ok"}}


@pytest.mark.usefixtures("valkey_client")
def test_readyz_is_a_503_problem_without_database(
    api: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    response = api.get("/api/v1/readyz")

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "upstream_unavailable"
    assert "database" not in response.text  # which dependency failed is only logged
    failed = [e for e in _log_events(capsys) if e["event"] == "readiness_check_failed"]
    assert [(e["check"], e["error"]) for e in failed] == [
        ("database", "DatabaseNotConfiguredError")
    ]


@pytest.fixture
def unreachable_valkey(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings  # noqa: PLC0415
    from tests.conftest import _reset_connection_caches  # noqa: PLC0415

    monkeypatch.setenv("VALKEY_URL", UNREACHABLE_VALKEY)
    get_settings.cache_clear()
    _reset_connection_caches()


@pytest.mark.usefixtures("migrated_app", "unreachable_valkey")
def test_readyz_fails_fast_when_valkey_is_unreachable(
    api: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    started = time.perf_counter()
    response = api.get("/api/v1/readyz")
    elapsed = time.perf_counter() - started

    assert response.status_code == 503
    assert elapsed < 3  # bounded by the Valkey socket timeouts, not the OS TCP timeout
    failed = [e["check"] for e in _log_events(capsys) if e["event"] == "readiness_check_failed"]
    assert failed == ["valkey"]


# --- /metrics ---------------------------------------------------------------------------------


def test_metrics_label_requests_by_route_name_not_path(api: TestClient) -> None:
    before = _sample(
        "http_request_duration_seconds_count", method="GET", route="get_item", status="200"
    )

    api.get("/api/v1/_test/items/secret-id-123")
    body = api.get("/api/v1/metrics").text

    after = _sample(
        "http_request_duration_seconds_count", method="GET", route="get_item", status="200"
    )
    assert after == before + 1
    assert "secret-id-123" not in body
    assert 'route="get_item"' in body


def test_unmatched_paths_share_one_label(api: TestClient) -> None:
    before = _sample(
        "http_request_duration_seconds_count", method="GET", route=UNMATCHED_ROUTE, status="404"
    )

    api.get("/api/v1/nope-1")
    api.get("/api/v1/nope-2")

    after = _sample(
        "http_request_duration_seconds_count", method="GET", route=UNMATCHED_ROUTE, status="404"
    )
    assert after == before + 2


@pytest.mark.parametrize(("path", "route"), [("upstream", "fail_upstream"), ("explode", "explode")])
def test_server_errors_are_counted(api: TestClient, path: str, route: str) -> None:
    before = _sample("http_request_errors_total", method="GET", route=route)

    status = api.get(f"/api/v1/_test/{path}").status_code

    assert status >= 500
    assert _sample("http_request_errors_total", method="GET", route=route) == before + 1


def test_client_errors_are_not_counted_as_errors(api: TestClient) -> None:
    before = _sample("http_request_errors_total", method="GET", route=UNMATCHED_ROUTE)

    api.get("/api/v1/does-not-exist")

    assert _sample("http_request_errors_total", method="GET", route=UNMATCHED_ROUTE) == before


def test_a_response_that_breaks_mid_stream_is_counted_as_aborted(api: TestClient) -> None:
    labels = {"method": "GET", "route": "stream_then_fail"}
    errors_before = _sample("http_request_errors_total", **labels)
    aborted_before = _sample("http_request_duration_seconds_count", status=ABORTED_STATUS, **labels)

    api.get("/api/v1/_test/stream")  # headers sent, then the body crashes (not re-raised here)

    assert _sample("http_request_errors_total", **labels) == errors_before + 1
    aborted = _sample("http_request_duration_seconds_count", status=ABORTED_STATUS, **labels)
    assert aborted == aborted_before + 1
    assert _sample("http_request_duration_seconds_count", status="200", **labels) == 0


def test_unknown_methods_share_one_label(api: TestClient) -> None:
    labels = {"method": "OTHER", "route": UNMATCHED_ROUTE}
    before = sum(
        _sample("http_request_duration_seconds_count", status=status, **labels)
        for status in ("404", "405")
    )

    api.request("SCANNERMETHOD", "/api/v1/healthz")

    after = sum(
        _sample("http_request_duration_seconds_count", status=status, **labels)
        for status in ("404", "405")
    ) + _sample(
        "http_request_duration_seconds_count", method="OTHER", route="healthz", status="405"
    )
    assert after >= before + 1
    assert "SCANNERMETHOD" not in api.get("/api/v1/metrics").text


def test_a_metrics_failure_never_breaks_the_request(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*_args: object) -> None:
        raise OSError("multiprocess dir not writable")

    monkeypatch.setattr("app.core.middleware.observe_request", broken)

    response = api.get("/api/v1/healthz")

    assert response.status_code == 200
    assert current_request_id() == "-"
    assert any(e["event"] == "metrics_failed" for e in _log_events(capsys))


def test_metrics_response_is_prometheus_text(api: TestClient) -> None:
    response = api.get("/api/v1/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain; version=")
    assert "# TYPE http_request_duration_seconds histogram" in response.text


_WORKER_SCRIPT = (
    "from app.core.metrics import observe_request;"
    "observe_request('GET', 'mp_probe', 200, True, 0.05)"
)


def test_multiprocess_mode_aggregates_every_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two worker processes write samples; one scrape (any process) sees both."""
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    env[MULTIPROC_ENV] = str(tmp_path)  # set before prometheus_client is imported
    for _ in range(2):
        subprocess.run(  # noqa: S603  # fixed argv
            [sys.executable, "-c", _WORKER_SCRIPT], cwd=API_ROOT, env=env, check=True
        )
    monkeypatch.setenv(MULTIPROC_ENV, str(tmp_path))

    body, content_type = metrics_payload()

    assert content_type.startswith("text/plain")
    assert (
        b'http_request_duration_seconds_count{method="GET",route="mp_probe",status="200"} 2.0'
        in body
    )


# --- contract and logging ---------------------------------------------------------------------


def test_internal_endpoints_are_not_in_the_openapi_contract() -> None:
    paths = create_app().openapi()["paths"]

    assert "/api/v1/healthz" in paths
    assert "/api/v1/readyz" not in paths
    assert "/api/v1/metrics" not in paths


def test_probes_and_scrapes_are_not_access_logged(
    api: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    api.get("/api/v1/metrics")
    api.get("/api/v1/readyz")

    assert not any(e["event"] == "request_finished" for e in _log_events(capsys))


@pytest.mark.usefixtures("unreachable_valkey")
def test_metrics_never_depend_on_valkey_or_the_database(api: TestClient) -> None:
    assert api.get("/api/v1/metrics").status_code == 200
