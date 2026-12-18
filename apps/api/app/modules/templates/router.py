"""HTTP layer of the template and doc type endpoints (docs/api.md "Templates and doc types")."""

from http import HTTPStatus
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.core.deps import current_staff, firm_write_limit
from app.core.errors import Problem
from app.core.plans import TEMPLATE_WRITE_RATE
from app.modules.auth.sessions import StaffContext
from app.modules.templates import service
from app.modules.templates.schemas import (
    DocTypeList,
    DocTypeOut,
    TemplateIn,
    TemplateList,
    TemplateListQuery,
    TemplateOut,
)

_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNAUTHORIZED.value: {"model": Problem, "description": "Not signed in"},
    HTTPStatus.FORBIDDEN.value: {"model": Problem, "description": "Not allowed or CSRF failed"},
}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    HTTPStatus.NOT_FOUND.value: {"model": Problem, "description": "No such template"},
}
_CONFLICT: dict[int | str, dict[str, Any]] = {
    HTTPStatus.CONFLICT.value: {"model": Problem, "description": "Conflicts with current state"},
}

templates_router = APIRouter(tags=["templates"], responses=_ERRORS)

Staff = Annotated[StaffContext, Depends(current_staff)]
# Writes also count against a per-firm rate (abuse cap, owner 2026-12-15).
Writer = Annotated[StaffContext, Depends(firm_write_limit("templates.write", TEMPLATE_WRITE_RATE))]


@templates_router.get("/doc-types")
def list_doc_types(_staff: Staff) -> DocTypeList:
    """Document types a checklist item can expect."""
    return DocTypeList(
        items=[DocTypeOut.model_validate(doc_type) for doc_type in service.list_doc_types()]
    )


@templates_router.get("/templates")
def list_templates(query: Annotated[TemplateListQuery, Query()], staff: Staff) -> TemplateList:
    """Live templates (or archived ones) by name, with item counts."""
    return service.list_templates(staff, archived=query.archived)


@templates_router.post("/templates", status_code=HTTPStatus.CREATED, responses=_CONFLICT)
def create_template(body: TemplateIn, staff: Writer) -> TemplateOut:
    """Create a template with its items; `409 template_name_taken`/`template_limit_reached`."""
    return service.create_template(staff, body)


@templates_router.get("/templates/{template_id}", responses=_NOT_FOUND)
def get_template(template_id: UUID, staff: Staff) -> TemplateOut:
    """A template with its items in order."""
    return service.get_template(staff, template_id)


@templates_router.put("/templates/{template_id}", responses=_NOT_FOUND | _CONFLICT)
def replace_template(template_id: UUID, body: TemplateIn, staff: Writer) -> TemplateOut:
    """Replace the whole template, items included (new item ids); `409 template_archived`."""
    return service.replace_template(staff, template_id, body)


@templates_router.delete(
    "/templates/{template_id}", status_code=HTTPStatus.NO_CONTENT, responses=_NOT_FOUND
)
def archive_template(template_id: UUID, staff: Writer) -> Response:
    """Archive (templates are never deleted: series may still point at them)."""
    service.archive_template(staff, template_id)
    return Response(status_code=HTTPStatus.NO_CONTENT)
