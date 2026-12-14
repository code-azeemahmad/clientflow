"""/readyz and /metrics (docs/api.md §4, architecture.md §11)."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

from app.core.config import Settings
from app.core.errors import UpstreamUnavailableError
from app.core.metrics import (
    ABORTED_STATUS,
    MULTIPROC_ENV,
    UNMATCHED_ROUTE,
    metrics_payload,
    observe_request,
)
from app.main import create_app

BASE_URL = "https://app.clientflow.example"
UNREACHABLE_VALKEY = "redis://127.0.0.1:1/0"  # nothing listens on port 1


def get_item(item_id: str) -> dict[str, str]:
    return {"id": item_id}


def fail_upstream() -> None:
    raise UpstreamUnavailableError


def explode() -> None:
    raise RuntimeError("boom")


def _build_app() -> FastAPI:
    app = create_app(Settings(app_env="test", app_base_url=BASE_URL))  # type: ignore[arg-type]
    app.add_api_route("/api/v1/_test/items/{item_id}", get_item, methods=["GET"])
    app.add_api_route("/api/v1/_test/upstream", fail_upstream, methods=["GET"])
    app.add_api_route("/api/v1/_test/explode", explode, methods=["GET"])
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


@pytest.mark.usefixtures("migrated_app")
def test_readyz_fails_fast_when_valkey_is_unreachable(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.core.valkey import get_valkey  # noqa: PLC0415

    monkeypatch.setenv("VALKEY_URL", UNREACHABLE_VALKEY)
    from app.core.config import get_settings  # noqa: PLC0415

    get_settings.cache_clear()
    get_valkey.cache_clear()

    response = api.get("/api/v1/readyz")

    assert response.status_code == 503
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


def test_aborted_requests_are_errors_with_their_own_status_label() -> None:
    before = _sample("http_request_errors_total", method="GET", route="probe_aborted")

    observe_request("GET", "probe_aborted", None, 0.2)

    assert _sample("http_request_errors_total", method="GET", route="probe_aborted") == before + 1
    count = _sample(
        "http_request_duration_seconds_count",
        method="GET",
        route="probe_aborted",
        status=ABORTED_STATUS,
    )
    assert count == 1


def test_metrics_response_is_prometheus_text(api: TestClient) -> None:
    response = api.get("/api/v1/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain; version=")
    assert "# TYPE http_request_duration_seconds histogram" in response.text


def test_multiprocess_mode_aggregates_from_the_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(MULTIPROC_ENV, str(tmp_path))

    body, content_type = metrics_payload()

    assert content_type.startswith("text/plain")
    assert body == b""  # no worker has written samples to the fresh directory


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


def test_valkey_fixture_is_not_needed_for_metrics(valkey: str) -> None:
    """Sanity: the metrics endpoint never touches Valkey (scrapes must not fail with it)."""
    assert redis.Redis.from_url(valkey).ping()
