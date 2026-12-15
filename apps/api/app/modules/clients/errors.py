"""Client errors other modules raise too (requests refuse archived clients)."""

from app.core.errors import ConflictError


class ClientEmailTakenError(ConflictError):
    code = "client_email_taken"
    default_detail = "Another client of this practice already uses this email address."


class OpenRequestsError(ConflictError):
    code = "client_has_open_requests"
    default_detail = (
        "This client has open requests. Archive with cancel_open_requests to cancel them."
    )


class ClientArchivedError(ConflictError):
    code = "client_archived"
    default_detail = "Archived clients cannot be changed."


class ClientLimitError(ConflictError):
    code = "client_limit_reached"
    default_detail = "This practice has reached its limit of clients."
