"""ClientFlow API application factory.

`create_app()` wires routers, middleware and exception handlers. The module-level `app`
is the ASGI entry point used by uvicorn (`uvicorn app.main:app`).
"""

from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute

from app.core.config import Settings, get_settings
from app.core.csrf import csrf_protect
from app.core.errors import PROBLEM_RESPONSES, register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import BodySizeLimitMiddleware, RequestContextMiddleware
from app.core.ops import ops_router
from app.modules.auth.router import auth_router
from app.modules.classification.router import review_router
from app.modules.clients.router import clients_router
from app.modules.dashboard.router import dashboard_router
from app.modules.firms.router import firm_router
from app.modules.notifications.router import notifications_router
from app.modules.outbox.router import outbox_router
from app.modules.portal.router import portal_router
from app.modules.requests.router import requests_router
from app.modules.templates.router import templates_router
from app.modules.uploads.router import uploads_router
from app.seed import catalog

API_PREFIX = "/api/v1"


def _operation_id(route: APIRoute) -> str:
    """Use the route function name as the OpenAPI operationId (clean RTK Query hook names)."""
    return route.name


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app. Without `settings`, reads the environment and fails fast if invalid."""
    settings = settings or get_settings()
    configure_logging()
    # Read and validate the seed catalogue now: a broken seed file fails the deploy, not the
    # first sign-up (which would make sign-up answer 500 only for unregistered addresses).
    catalog.doc_types()
    catalog.system_templates()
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
        dependencies=[Depends(csrf_protect)],  # every non-GET, on every route
    )
    app.state.settings = settings
    register_error_handlers(app)
    # Added first, so it runs inside the request-id middleware (a 413 still carries the id).
    app.add_middleware(BodySizeLimitMiddleware, base_url=str(settings.app_base_url))
    app.add_middleware(RequestContextMiddleware, base_url=str(settings.app_base_url))
    app.include_router(ops_router, prefix=API_PREFIX)
    app.include_router(auth_router, prefix=API_PREFIX)
    app.include_router(firm_router, prefix=API_PREFIX)
    app.include_router(clients_router, prefix=API_PREFIX)
    app.include_router(dashboard_router, prefix=API_PREFIX)
    app.include_router(notifications_router, prefix=API_PREFIX)
    app.include_router(outbox_router, prefix=API_PREFIX)
    app.include_router(portal_router, prefix=API_PREFIX)
    app.include_router(requests_router, prefix=API_PREFIX)
    app.include_router(review_router, prefix=API_PREFIX)
    app.include_router(templates_router, prefix=API_PREFIX)
    app.include_router(uploads_router, prefix=API_PREFIX)
    return app


app = create_app()
