"""Checklist templates and document types. Never imports FastAPI.

T3.2: the system templates every firm starts with, and the doc type catalogue. The templates
API (list, create, replace, archive) arrives in T3.4.
"""

from uuid import UUID, uuid4

from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.modules.templates.models import ChecklistTemplate, TemplateItem
from app.seed import catalog
from app.seed.catalog import DocType


def list_doc_types() -> tuple[DocType, ...]:
    """Every allowed `expected_doc_type`, in catalogue order (the same for every firm).

    Routers call services, never `app.seed` directly: keep this even though it only delegates.
    """
    return catalog.doc_types()


def copy_system_templates(db: Session, firm_id: UUID) -> None:
    """Give a new firm its own editable copy of every system template.

    Call inside `tenant_session(firm_id)`, in the transaction that creates the firm.
    """
    templates = catalog.system_templates()
    template_ids = [uuid4() for _ in templates]
    db.execute(
        insert(ChecklistTemplate),
        [
            {
                "id": template_id,
                "firm_id": firm_id,
                "name": template.name,
                "description": template.description,
                "default_recurrence": template.default_recurrence,
            }
            for template_id, template in zip(template_ids, templates, strict=True)
        ],
    )
    db.execute(
        insert(TemplateItem),
        [
            {
                "firm_id": firm_id,
                "template_id": template_id,
                "position": position,
                **item.model_dump(),
            }
            for template_id, template in zip(template_ids, templates, strict=True)
            for position, item in enumerate(template.items)
        ],
    )
