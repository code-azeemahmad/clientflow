"""Every ORM model, imported once so `Base.metadata` is complete (Alembic, schema tests).

Add each new `app/modules/*/models.py` here.
"""

from app.modules.audit.models import AuditEvent
from app.modules.auth.models import AuthToken, MfaRecoveryCode, StaffSession, User
from app.modules.classification.models import Classification
from app.modules.clients.models import Client
from app.modules.firms.models import Firm, Membership
from app.modules.notifications.models import Notification
from app.modules.outbox.models import OutboxMessage
from app.modules.portal.models import PortalLink, PortalSession
from app.modules.requests.models import DocumentRequest, RequestItem, RequestSeries
from app.modules.templates.models import ChecklistTemplate, TemplateItem
from app.modules.uploads.models import Upload
from app.modules.webhooks.models import WebhookEvent

__all__ = [
    "AuditEvent",
    "AuthToken",
    "ChecklistTemplate",
    "Classification",
    "Client",
    "DocumentRequest",
    "Firm",
    "Membership",
    "MfaRecoveryCode",
    "Notification",
    "OutboxMessage",
    "PortalLink",
    "PortalSession",
    "RequestItem",
    "RequestSeries",
    "StaffSession",
    "TemplateItem",
    "Upload",
    "User",
    "WebhookEvent",
]
