"""Checklist templates and document types (FR-TPL-01/02). Never imports FastAPI.

Every query runs in `tenant_session(staff.firm_id)` and also filters by `firm_id`; another
firm's template is `404`, the same as a missing one. A request copies a template's items, so
replacing or archiving a template never changes a request already made from it.
"""

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import tenant_session
from app.core.errors import ConflictError, FieldError, NotFoundError, ValidationFailedError
from app.core.plans import DEMO_MAX_TEMPLATES, MAX_TEMPLATES
from app.modules.firms.models import Firm
from app.modules.templates.models import ChecklistTemplate, TemplateItem
from app.modules.templates.schemas import (
    TemplateIn,
    TemplateItemIn,
    TemplateItemOut,
    TemplateList,
    TemplateOut,
    TemplateSummary,
)
from app.seed import catalog
from app.seed.catalog import DocType

if TYPE_CHECKING:  # sessions -> firms.service -> templates.service: a runtime import is circular
    from app.modules.auth.sessions import StaffContext

_UNIQUE_NAME = "uq_checklist_templates_firm_id_name"


class TemplateNameTakenError(ConflictError):
    code = "template_name_taken"
    default_detail = "This practice already has a template with this name (it may be archived)."


class TemplateArchivedError(ConflictError):
    code = "template_archived"
    default_detail = "Archived templates cannot be changed."


class TemplateLimitError(ConflictError):
    code = "template_limit_reached"
    default_detail = "This practice has reached its limit of templates."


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


def list_templates(staff: StaffContext, *, archived: bool) -> TemplateList:
    """Live (or archived) templates by name, with their item counts."""
    item_count = (
        select(func.count())
        .where(
            TemplateItem.firm_id == ChecklistTemplate.firm_id,
            TemplateItem.template_id == ChecklistTemplate.id,
        )
        .scalar_subquery()
    )
    query = (
        select(ChecklistTemplate, item_count.label("item_count"))
        .where(
            ChecklistTemplate.firm_id == staff.firm_id,
            ChecklistTemplate.is_archived.is_(archived),
        )
        .order_by(ChecklistTemplate.name, ChecklistTemplate.id)
    )
    with tenant_session(staff.firm_id) as db:
        rows = db.execute(query).all()
        return TemplateList(
            items=[
                TemplateSummary(
                    id=template.id,
                    name=template.name,
                    description=template.description,
                    default_recurrence=template.default_recurrence,
                    item_count=count,
                    is_archived=template.is_archived,
                    updated_at=template.updated_at,
                )
                for template, count in rows
            ]
        )


def get_template(staff: StaffContext, template_id: UUID) -> TemplateOut:
    with tenant_session(staff.firm_id) as db:
        return _out(db, _get(db, staff.firm_id, template_id))


def create_template(staff: StaffContext, data: TemplateIn) -> TemplateOut:
    """`409 template_name_taken` or `template_limit_reached`; unknown doc types are `422`."""
    check_doc_types(data.items)
    with tenant_session(staff.firm_id) as db:
        # Templates per firm, archived included (they stay as rows): keeps the unpaged list
        # small and bounds what one account stores. The firm lock serialises creates so the
        # cap holds (same lock as invitations take).
        is_demo = db.execute(
            select(Firm.is_demo).where(Firm.id == staff.firm_id).with_for_update(key_share=True)
        ).scalar_one()
        limit = DEMO_MAX_TEMPLATES if is_demo else MAX_TEMPLATES
        count = db.scalar(select(func.count()).where(ChecklistTemplate.firm_id == staff.firm_id))
        if (count or 0) >= limit:
            raise TemplateLimitError(f"A practice can have at most {limit} templates.")
        template = ChecklistTemplate(
            firm_id=staff.firm_id,
            name=data.name,
            description=data.description,
            default_recurrence=data.default_recurrence,
        )
        _save(db, template)
        _insert_items(db, staff.firm_id, template.id, data.items)
        return _out(db, template)


def replace_template(staff: StaffContext, template_id: UUID, data: TemplateIn) -> TemplateOut:
    """Replace the name, settings and every item in one transaction (item ids change)."""
    check_doc_types(data.items)
    with tenant_session(staff.firm_id) as db:
        template = _get(db, staff.firm_id, template_id, lock=True)
        if template.is_archived:
            raise TemplateArchivedError
        template.name = data.name
        template.description = data.description
        template.default_recurrence = data.default_recurrence
        template.updated_at = func.now()  # also when only the items change
        _save(db, template)
        db.execute(
            delete(TemplateItem).where(
                TemplateItem.firm_id == staff.firm_id, TemplateItem.template_id == template_id
            )
        )
        _insert_items(db, staff.firm_id, template_id, data.items)
        db.refresh(template)  # `updated_at` from the database
        return _out(db, template)


def archive_template(staff: StaffContext, template_id: UUID) -> None:
    """Hide a template from new requests; requests already made keep their items. Archiving
    an archived template changes nothing."""
    with tenant_session(staff.firm_id) as db:
        template = _get(db, staff.firm_id, template_id, lock=True)
        if not template.is_archived:
            template.is_archived = True
            db.flush()


def check_doc_type(code: str, field: str) -> None:
    """`422 unknown_doc_type` on `field` when `code` is not in the catalogue."""
    check_doc_types_at([(field, code)])


def check_doc_types(items: Sequence[TemplateItemIn], field: str = "items") -> None:
    """`422 unknown_doc_type` on `<field>.N.expected_doc_type` for codes not in the catalogue."""
    check_doc_types_at(
        (f"{field}.{index}.expected_doc_type", item.expected_doc_type)
        for index, item in enumerate(items)
    )


def check_doc_types_at(fields: Iterable[tuple[str, str]]) -> None:
    known = {doc_type.code for doc_type in catalog.doc_types()}
    errors = [
        FieldError(
            field=field, code="unknown_doc_type", message="Not a document type from GET /doc-types."
        )
        for field, code in fields
        if code not in known
    ]
    if errors:
        raise ValidationFailedError(errors)


def _get(db: Session, firm_id: UUID, template_id: UUID, *, lock: bool = False) -> ChecklistTemplate:
    query = select(ChecklistTemplate).where(
        ChecklistTemplate.firm_id == firm_id, ChecklistTemplate.id == template_id
    )
    # FOR NO KEY UPDATE: inserts that reference the template (items, requests) are not blocked.
    locked = query.with_for_update(key_share=True)
    template = db.execute(locked if lock else query).scalar_one_or_none()
    if template is None:
        raise NotFoundError
    return template


def _save(db: Session, template: ChecklistTemplate) -> None:
    """Flush in a savepoint so a duplicate name becomes a clean `409`."""
    try:
        with db.begin_nested():
            db.add(template)
            db.flush()
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) == _UNIQUE_NAME:
            raise TemplateNameTakenError from None
        raise


def _insert_items(
    db: Session, firm_id: UUID, template_id: UUID, items: Sequence[TemplateItemIn]
) -> None:
    db.execute(
        insert(TemplateItem),
        [
            {
                "firm_id": firm_id,
                "template_id": template_id,
                "position": position,
                **item.model_dump(),
            }
            for position, item in enumerate(items)
        ],
    )


def _out(db: Session, template: ChecklistTemplate) -> TemplateOut:
    items = db.scalars(
        select(TemplateItem)
        .where(TemplateItem.firm_id == template.firm_id, TemplateItem.template_id == template.id)
        .order_by(TemplateItem.position)
    ).all()
    return TemplateOut.model_validate(
        {
            "id": template.id,
            "name": template.name,
            "description": template.description,
            "default_recurrence": template.default_recurrence,
            "is_archived": template.is_archived,
            "created_at": template.created_at,
            "updated_at": template.updated_at,
            "items": [TemplateItemOut.model_validate(item) for item in items],
        }
    )


def items_for_request(db: Session, firm_id: UUID, template_id: UUID) -> list[TemplateItemIn]:
    """A live template's items, in order, to copy into a new request.

    `404` for a missing or another firm's template, `409 template_archived` for an archived one.
    """
    template = _get(db, firm_id, template_id)
    if template.is_archived:
        raise TemplateArchivedError("Archived templates cannot be used for new requests.")
    rows = db.scalars(
        select(TemplateItem)
        .where(TemplateItem.firm_id == firm_id, TemplateItem.template_id == template_id)
        .order_by(TemplateItem.position)
    ).all()
    return [
        TemplateItemIn.model_construct(
            title=row.title,
            help_text=row.help_text,
            expected_doc_type=row.expected_doc_type,
            required=row.required,
            allow_multiple=row.allow_multiple,
        )
        for row in rows
    ]
