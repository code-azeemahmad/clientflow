"""Request context: request id, one access-log line, and the last-resort 500.

Pure ASGI (not BaseHTTPMiddleware) so contextvars flow into the endpoint, and so the 500
it sends for an unhandled exception still carries `X-Request-ID` (Starlette's own
ServerErrorMiddleware sits outside the app middleware and would drop the header).
"""

import time
from http import HTTPStatus

import structlog
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import ProblemSpec, problem_response
from app.core.metrics import observe_request, route_label
from app.core.request_context import (
    REQUEST_ID_HEADER,
    accept_request_id,
    reset_request_id,
    set_request_id,
)

log = structlog.get_logger()

# Probes and the scraper hit these every few seconds; an access line each would drown the logs.
QUIET_PATHS = frozenset({"/api/v1/healthz", "/api/v1/readyz", "/api/v1/metrics"})
INTERNAL_ERROR_DETAIL = "An unexpected error occurred. Quote the request id if you contact us."


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp, base_url: str) -> None:
        self.app = app
        self.base_url = base_url

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = accept_request_id(Headers(scope=scope).get(REQUEST_ID_HEADER))
        token = set_request_id(request_id)
        response_status: int | None = None  # None: the client got no response at all
        response_started = False
        response_completed = False
        started_at = time.perf_counter()

        async def send_with_request_id(message: Message) -> None:
            nonlocal response_status, response_started, response_completed
            if message["type"] == "http.response.start":
                response_started = True
                response_status = message["status"]
                message.setdefault("headers", [])
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            elif message["type"] == "http.response.body" and not message.get("more_body"):
                response_completed = True
            await send(message)

        with structlog.contextvars.bound_contextvars(request_id=request_id):
            try:
                await self.app(scope, receive, send_with_request_id)
            except Exception:
                log.exception("unhandled_error", method=scope["method"], path=scope["path"])
                if response_started:
                    raise  # headers already sent: the server can only abort the connection
                response = problem_response(
                    self.base_url,
                    ProblemSpec(
                        HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", INTERNAL_ERROR_DETAIL
                    ),
                )
                await response(scope, receive, send_with_request_id)
            finally:
                try:
                    self._record(scope, response_status, response_completed, started_at)
                finally:
                    reset_request_id(token)

    @staticmethod
    def _record(scope: Scope, status: int | None, completed: bool, started_at: float) -> None:
        """Metrics + access line. Never lets an observability failure replace the response."""
        duration = time.perf_counter() - started_at
        try:
            observe_request(scope["method"], route_label(scope), status, completed, duration)
        except Exception:
            log.exception("metrics_failed")
        if scope["path"] not in QUIET_PATHS:
            log.info(
                "request_finished",
                method=scope["method"],
                path=scope["path"],  # never the query string
                status=status,
                aborted=not completed,  # crashed mid-stream or cancelled
                duration_ms=round(duration * 1000, 1),
            )
