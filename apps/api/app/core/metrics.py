"""Prometheus metrics for the API (scraped at /api/v1/metrics; Nginx denies it publicly).

The `route` label is the matched route's name (the endpoint function, also its unique
OpenAPI operationId, e.g. `get_request`), never the raw path, so ids cannot explode
cardinality; unmatched paths share `route="unmatched"`. (FastAPI 0.168 resolves included
routers lazily: `scope["route"].path` lacks the router prefix, so the template is ambiguous.)

Production runs several uvicorn workers. With `PROMETHEUS_MULTIPROC_DIR` set (an empty
directory per container start, e.g. a tmpfs), every worker writes its samples there and
`/metrics` aggregates all of them; without it the process-local default registry is used.
"""

import os

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from prometheus_client.multiprocess import MultiProcessCollector
from starlette.routing import BaseRoute
from starlette.types import Scope

MULTIPROC_ENV = "PROMETHEUS_MULTIPROC_DIR"
UNMATCHED_ROUTE = "unmatched"
ABORTED_STATUS = "aborted"  # the client got no complete response
SERVER_ERROR = 500

REQUEST_DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency by route name, method and status.",
    ["method", "route", "status"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)
REQUEST_ERRORS = Counter(
    "http_request_errors",  # exposed as http_request_errors_total
    "HTTP requests that ended in a 5xx or were aborted, by route name and method.",
    ["method", "route"],
)


def route_label(scope: Scope) -> str:
    """The matched route's name, set on the scope by the router; else `unmatched`."""
    route = scope.get("route")
    if isinstance(route, BaseRoute) and isinstance(name := getattr(route, "name", None), str):
        return name
    return UNMATCHED_ROUTE


def observe_request(method: str, route: str, status: int | None, duration_seconds: float) -> None:
    status_label = ABORTED_STATUS if status is None else str(status)
    REQUEST_DURATION.labels(method, route, status_label).observe(duration_seconds)
    if status is None or status >= SERVER_ERROR:
        REQUEST_ERRORS.labels(method, route).inc()


def metrics_payload() -> tuple[bytes, str]:
    """The exposition body and its content type, aggregated across workers if multiprocess."""
    if os.environ.get(MULTIPROC_ENV):
        registry = CollectorRegistry()
        MultiProcessCollector(registry)  # type: ignore[no-untyped-call]  # untyped upstream
        return generate_latest(registry), CONTENT_TYPE_LATEST
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
