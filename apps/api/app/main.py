"""ClientFlow API application factory.

`create_app()` wires routers, middleware and exception handlers. The module-level `app`
is the ASGI entry point used by uvicorn (`uvicorn app.main:app`).
"""

from typing import Literal

from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict

from app.core.config import Settings, get_settings
from app.core.errors import PROBLEM_RESPONSES, register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware

API_PREFIX = "/api/v1"


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]


def _operation_id(route: APIRoute) -> str:
    """Use the route function name as the OpenAPI operationId (clean RTK Query hook names)."""
    return route.name


ops_router = APIRouter(tags=["ops"])


@ops_router.get("/healthz", response_model=HealthResponse)
def healthz() -> HealthResponse:
    """Liveness probe: the process is up and serving requests. No dependencies are checked."""
    return HealthResponse(status="ok")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app. Without `settings`, reads the environment and fails fast if invalid."""
    settings = settings or get_settings()
    configure_logging()
    # Interactive docs and the live schema are for local/test only (docs/api.md §1); the
    # public contract is the committed contracts/openapi.json (`app.openapi()` still works).
    is_production = settings.app_env == "production"
    app = FastAPI(
        title="ClientFlow API",
        version="0.1.0",
        docs_url=None if is_production else "/api/docs",
        redoc_url=None,
        openapi_url=None if is_production else "/api/openapi.json",
        generate_unique_id_function=_operation_id,
        responses=PROBLEM_RESPONSES,  # every route documents the problem shape
    )
    app.state.settings = settings
    register_error_handlers(app)
    app.add_middleware(RequestContextMiddleware, base_url=str(settings.app_base_url))
    app.include_router(ops_router, prefix=API_PREFIX)
    return app


app = create_app()
