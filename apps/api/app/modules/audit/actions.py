"""Audit action names (FR-AUD-01). Stored as text: renaming one breaks history filters.

Add new actions here; never pass a free string to `audit.service.record`.
"""

from enum import StrEnum


class AuditAction(StrEnum):
    # auth (P2)
    SIGNED_UP = "auth.signed_up"
    EMAIL_VERIFIED = "auth.email_verified"
    LOGIN_SUCCEEDED = "auth.login_succeeded"
    LOGIN_FAILED = "auth.login_failed"
    ACCOUNT_LOCKED = "auth.account_locked"
    LOGGED_OUT = "auth.logged_out"
    PASSWORD_RESET_REQUESTED = "auth.password_reset_requested"  # noqa: S105 - action name
    PASSWORD_RESET = "auth.password_reset"  # noqa: S105 - action name
    MFA_ENROLLED = "auth.mfa_enrolled"
    MFA_VERIFIED = "auth.mfa_verified"
    MFA_FAILED = "auth.mfa_failed"
    MFA_RECOVERY_CODE_USED = "auth.mfa_recovery_code_used"
    # firm and members (P2)
    FIRM_CREATED = "firm.created"
    FIRM_SETTINGS_UPDATED = "firm.settings_updated"
    MEMBER_INVITED = "member.invited"
    MEMBER_INVITE_CANCELLED = "member.invite_cancelled"
    MEMBER_JOINED = "member.joined"
    MEMBER_REMOVED = "member.removed"
    # sending, portal, uploads, review (P3-P4)
    REQUEST_SENT = "request.sent"
    REQUEST_CANCELLED = "request.cancelled"  # one request; an archive lists its own
    REMINDER_REQUESTED = "request.reminder_requested"  # "Send reminder now", by staff
    RECURRENCE_STARTED = "request.recurrence_started"  # metadata: series_id, every
    RECURRENCE_STOPPED = "request.recurrence_stopped"
    PORTAL_LINK_ROTATED = "portal.link_rotated"
    PORTAL_SESSION_STARTED = "portal.session_started"
    PORTAL_PREVIEW_OPENED = "portal.preview_opened"
    UPLOAD_COMPLETED = "upload.completed"
    UPLOAD_DELETED = "upload.deleted"
    UPLOAD_SCANNED = "upload.scanned"  # metadata: result (clean, infected, rejected_type)
    UPLOAD_MOVED = "upload.moved"  # by staff; metadata: request_id, from, to (item ids)
    DOCUMENT_DOWNLOADED = "document.downloaded"
    DOCUMENT_PREVIEWED = "document.previewed"  # opened in the browser by staff
    ITEM_ACCEPTED = "item.accepted"
    ITEM_REJECTED = "item.rejected"
    ITEM_NOT_APPLICABLE = "item.not_applicable"
    ITEM_NA_PROPOSED = "item.na_proposed"  # by the client, through the portal
    ITEM_NOTE_CHANGED = "item.note_changed"
    ITEM_REMOVED = "item.removed"
    # clients (P3): where request emails and portal links go
    CLIENT_EMAIL_CHANGED = "client.email_changed"
    CLIENT_ARCHIVED = "client.archived"
    # billing, retention (P7)
    SUBSCRIPTION_CHANGED = "billing.subscription_changed"
    DOCUMENT_PURGED = "retention.document_purged"
