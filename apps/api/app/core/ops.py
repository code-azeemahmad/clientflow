"""Operational endpoints (docs/api.md §4 "Webhooks and ops").

- `/healthz` (public): liveness, no dependencies (UptimeRobot, Docker restart policy).
- `/readyz` (internal): Postgres and Valkey answer; 503 problem otherwise.
- `/metrics` (internal; Nginx denies it publicly): Prometheus exposition.

`/readyz` and `/metrics` are left out of the OpenAPI contract: no client should call them.
"""

from collections.abc import Callable
from typing import Literal

import structlog
from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from app.core.db import get_engine
from app.core.errors import UpstreamUnavailableError
from app.core.metrics import metrics_payload
from app.core.valkey import get_valkey

log = structlog.get_logger()

ops_router = APIRouter(tags=["ops"])

NOT_READY_DETAIL = "The service is not ready. Try again shortly."
CHECK_TIMEOUT_MS = 2000


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]


class ReadinessResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    checks: dict[str, Literal["ok"]]


def _check_database() -> None:
    # connect_timeout bounds connecting; this bounds a server that accepts but hangs.
    with get_engine().begin() as connection:
        connection.execute(text(f"SET LOCAL statement_timeout = '{CHECK_TIMEOUT_MS}ms'"))
        connection.execute(text("SELECT 1"))


def _check_valkey() -> None:
    if not get_valkey().ping():
        raise ConnectionError("Valkey did not answer PING")


READINESS_CHECKS: dict[str, Callable[[], None]] = {
    "database": _check_database,
    "valkey": _check_valkey,
}


def _failed_checks() -> list[str]:
    failed = []
    for name, check in READINESS_CHECKS.items():
        try:
            check()
        except Exception as exc:  # any failure means "not ready"
            # Type only: driver messages can carry hosts or DSN fragments.
            log.warning("readiness_check_failed", check=name, error=type(exc).__name__)
            failed.append(name)
    return failed


@ops_router.get("/healthz", response_model=HealthResponse)
def healthz() -> HealthResponse:
    """Liveness probe: the process is up and serving requests. No dependencies are checked."""
    return HealthResponse(status="ok")


@ops_router.get("/readyz", response_model=ReadinessResponse, include_in_schema=False)
def readyz() -> ReadinessResponse:
    """Readiness probe: every dependency a request needs answers. Which one failed is only
    logged (`readiness_check_failed`), not returned."""
    if _failed_checks():
        raise UpstreamUnavailableError(NOT_READY_DETAIL)
    return ReadinessResponse(status="ok", checks=dict.fromkeys(READINESS_CHECKS, "ok"))


@ops_router.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    body, content_type = metrics_payload()
    return Response(content=body, media_type=content_type)
