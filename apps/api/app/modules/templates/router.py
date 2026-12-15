"""HTTP layer of the template and doc type endpoints (docs/api.md "Templates and doc types")."""

from http import HTTPStatus
from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.core.deps import current_staff
from app.core.errors import Problem
from app.modules.auth.sessions import StaffContext
from app.modules.templates import service
from app.modules.templates.schemas import DocTypeList, DocTypeOut

_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNAUTHORIZED.value: {"model": Problem, "description": "Not signed in"},
    HTTPStatus.FORBIDDEN.value: {"model": Problem, "description": "Not allowed"},
}

templates_router = APIRouter(tags=["templates"], responses=_ERRORS)

Staff = Annotated[StaffContext, Depends(current_staff)]


@templates_router.get("/doc-types")
def list_doc_types(_staff: Staff) -> DocTypeList:
    """Document types a checklist item can expect."""
    return DocTypeList(
        items=[DocTypeOut.model_validate(doc_type) for doc_type in service.list_doc_types()]
    )
