"""ClientFlow API application factory.

`create_app()` wires routers, middleware and exception handlers. The module-level `app`
is the ASGI entry point used by uvicorn (`uvicorn app.main:app`).
"""

from typing import Literal

from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict

from app.core.config import Settings, get_settings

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
    app = FastAPI(
        title="ClientFlow API",
        version="0.1.0",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        generate_unique_id_function=_operation_id,
    )
    app.state.settings = settings
    app.include_router(ops_router, prefix=API_PREFIX)
    return app


app = create_app()
