"""Firm settings (FR-FIRM-01). Never imports FastAPI."""

from sqlalchemy import select

from app.core.db import tenant_session
from app.core.errors import ForbiddenError
from app.core.request_context import RequestMeta
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.auth.sessions import StaffContext
from app.modules.dashboard.cache import invalidates_summary
from app.modules.firms.models import Firm
from app.modules.firms.schemas import FirmSettings, FirmSettingsUpdate
from app.modules.firms.service import confirm_owner, get_firm
from app.modules.reminders.schemas import Reminders


def read_settings(staff: StaffContext) -> FirmSettings:
    with tenant_session(staff.firm_id) as db:
        return FirmSettings.model_validate(get_firm(db, staff.firm_id))


@invalidates_summary  # a new time zone moves "today": overdue and due-in-7-days change
def update_settings(
    staff: StaffContext, changes: FirmSettingsUpdate, request_meta: RequestMeta
) -> FirmSettings:
    """Owner only. Audits the names of the fields that changed."""
    if staff.role != "owner":  # the route checks it too; the service holds the rule
        raise ForbiddenError
    values = {
        name: value
        for name, value in changes.model_dump(exclude_unset=True).items()
        if value is not None  # an explicit null changes nothing: every field is NOT NULL
    }
    with tenant_session(staff.firm_id) as db:
        firm = db.execute(
            select(Firm).where(Firm.id == staff.firm_id).with_for_update(key_share=True)
        ).scalar_one()
        confirm_owner(db, staff.firm_id, staff.user_id)  # removed since the session check?
        if changes.reminder_defaults is not None:
            current = Reminders.model_validate(firm.reminder_defaults)
            merged = changes.reminder_defaults.over(current)
            if merged == current:
                del values["reminder_defaults"]
            else:
                values["reminder_defaults"] = merged.model_dump()
        changed = sorted(name for name, value in values.items() if getattr(firm, name) != value)
        for name in changed:
            setattr(firm, name, values[name])
        if changed:
            record(
                db,
                staff.firm_id,
                Actor.user(staff.user_id),
                AuditAction.FIRM_SETTINGS_UPDATED,
                Entity("firm", staff.firm_id),
                metadata={"fields": changed},
                request_meta=request_meta,
            )
        db.flush()
        return FirmSettings.model_validate(firm)
