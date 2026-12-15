"""Every route of the app, hidden ones included, so security tests cannot miss one."""

from fastapi import FastAPI
from fastapi.routing import APIRoute, iter_route_contexts


def api_routes(app: FastAPI) -> list[tuple[str, str]]:
    """Sorted `(METHOD, path)` pairs of the API routes."""
    return sorted(
        (method, context.path)
        for context in iter_route_contexts(app.routes)
        if isinstance(context.original_route, APIRoute)
        for method in context.methods or ()
    )


def other_route_paths(app: FastAPI) -> set[str | None]:
    """Anything that is not an API route (docs pages, mounts, WebSockets)."""
    return {
        context.path
        for context in iter_route_contexts(app.routes)
        if not isinstance(context.original_route, APIRoute)
    }
