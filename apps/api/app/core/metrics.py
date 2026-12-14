"""Prometheus metrics for the API (scraped at /api/v1/metrics; Nginx denies it publicly).

The `route` label is the matched route's name (the endpoint function, also its unique
OpenAPI operationId, e.g. `get_request`), never the raw path, so ids cannot explode
cardinality; unmatched paths share `route="unmatched"`. Route function names must stay
unique across routers (they are the OpenAPI operationIds too, tested). FastAPI 0.168
resolves included routers lazily, so `scope["route"].path` lacks the router prefix and
the template alone would be ambiguous.

Production runs several uvicorn workers. With `PROMETHEUS_MULTIPROC_DIR` set (an empty
directory per container start, e.g. a tmpfs), every worker writes its samples there and
`/metrics` aggregates all of them; without it the process-local default registry is used.
The variable must be in the process environment before `prometheus_client` is first
imported (it picks its value storage at import): set it on the api container, not in
Settings/.env, and not on Celery containers sharing the image (or give them their own
directory). Only counters/histograms here: plain `uvicorn --workers` has no hook to clean up
a dead worker's files, which is harmless for those but wrong for `live*` gauges.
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
# Methods come from the raw request line: anything else would mint a new series per scanner.
KNOWN_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
OTHER_METHOD = "OTHER"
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


def method_label(method: str) -> str:
    return method if method in KNOWN_METHODS else OTHER_METHOD


def observe_request(
    method: str, route: str, status: int | None, completed: bool, duration_seconds: float
) -> None:
    """`completed=False`: no full response reached the client (crash mid-stream, cancel)."""
    aborted = status is None or not completed
    status_label = ABORTED_STATUS if aborted else str(status)
    method = method_label(method)
    REQUEST_DURATION.labels(method, route, status_label).observe(duration_seconds)
    if aborted or (status is not None and status >= SERVER_ERROR):
        REQUEST_ERRORS.labels(method, route).inc()


def metrics_payload() -> tuple[bytes, str]:
    """The exposition body and its content type, aggregated across workers if multiprocess."""
    if os.environ.get(MULTIPROC_ENV):
        registry = CollectorRegistry()
        MultiProcessCollector(registry)  # type: ignore[no-untyped-call]  # untyped upstream
        return generate_latest(registry), CONTENT_TYPE_LATEST
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
