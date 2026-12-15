"""The request status machine (FR-REQ-02). Never imports FastAPI.

    draft ─send (P4)─► sent ─first item moves (P4 upload)─► in_progress ─► complete
      └──────────────────┴────────────── cancel ──────────────┘

- `sent`/`in_progress` → `complete` happens on its own once every required item is accepted
  or not applicable (`next_status`); a request with only optional items completes once all
  of them are.
- `complete` and `cancelled` are final: a closed request is never reopened.
- Callers that change items (T3.6 review, P4 uploads) call `recompute_status` afterwards.
"""

from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError
from app.modules.requests.models import DocumentRequest, RequestItem

CLOSED_STATUSES = frozenset({"complete", "cancelled"})
DONE_ITEM_STATUSES = ("accepted", "not_applicable")

# Every move a request may make; anything else is a bug or a stale client.
TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"sent", "cancelled"}),
    "sent": frozenset({"in_progress", "complete", "cancelled"}),
    "in_progress": frozenset({"complete", "cancelled"}),
    "complete": frozenset(),
    "cancelled": frozenset(),
}


# Review moves staff may make on an item (FR-REQ-03): target -> statuses it can come from.
# `received` and `na_proposed` are set by the client's upload or proposal (P4), never here.
STAFF_ITEM_MOVES: dict[str, frozenset[str]] = {
    "accepted": frozenset({"received"}),
    "rejected": frozenset({"received", "accepted"}),  # a note is required
    "not_applicable": frozenset({"missing", "na_proposed", "rejected"}),
    "missing": frozenset({"na_proposed", "not_applicable"}),  # undo a proposal or an N/A
}


def can_review(current: str, target: str) -> bool:
    return current in STAFF_ITEM_MOVES.get(target, frozenset())


class RequestClosedError(ConflictError):
    code = "request_closed"
    default_detail = "This request is complete or cancelled and can no longer change."


def can_transition(current: str, target: str) -> bool:
    return target in TRANSITIONS[current]


def next_status(current: str, items: Iterable[tuple[bool, str]]) -> str:
    """The status a request should have given its items as `(required, status)` pairs.

    Only moves the machine forward on its own: `sent` → `in_progress` once any item has left
    `missing`, and `sent`/`in_progress` → `complete` once every required item is done. Draft,
    complete and cancelled requests are left as they are.
    """
    if current not in ("sent", "in_progress"):
        return current
    pairs = list(items)
    # Only optional items: all of them must be done, or the request would close unseen.
    counted = [status for required, status in pairs if required] or [s for _, s in pairs]
    if counted and all(status in DONE_ITEM_STATUSES for status in counted):
        return "complete"
    if current == "sent" and any(status != "missing" for _, status in pairs):
        return "in_progress"
    return current


def apply_status(request: DocumentRequest, target: str, now: datetime) -> None:
    """Move a request to `target`, setting the timestamps that go with it.

    `409 request_closed` when the request is already closed; any other move the machine does
    not allow is a programming error (`ValueError`). Cancelling goes through
    `service.cancel_requests` (the single cancel path: portal links, purge date), never here.
    """
    if target == "cancelled":
        msg = "cancel through requests.service.cancel_requests"
        raise ValueError(msg)
    if request.status == target:
        return
    if request.status in CLOSED_STATUSES:
        raise RequestClosedError
    if not can_transition(request.status, target):
        msg = f"request status {request.status} -> {target} is not allowed"
        raise ValueError(msg)
    request.status = target
    if target == "sent":
        request.sent_at = now
    elif target == "complete":
        request.next_reminder_at = None  # reminders stop
        request.completed_at = now


def recompute_status(db: Session, request: DocumentRequest) -> str:
    """Re-derive the status from the items after they changed; returns the new status.

    Call with the request row locked, in the transaction that changed its items.
    """
    items = db.execute(
        select(RequestItem.required, RequestItem.status).where(
            RequestItem.firm_id == request.firm_id, RequestItem.request_id == request.id
        )
    ).all()
    target = next_status(request.status, ((row.required, row.status) for row in items))
    apply_status(request, target, datetime.now(UTC))
    return request.status
