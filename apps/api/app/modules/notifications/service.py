"""In-app notifications for staff (FR-NOT-01, docs/api.md "Notifications"). Never imports
FastAPI.

Writers call `notify_request()` inside the transaction that changed the request, so a
notification exists exactly when the change committed. Recipients (owner 2026-12-17): the
request's assignee, or every member when nobody is assigned, never the staff member who
caused the event. Titles name the client and the item or request (cut to fit); never a
filename, a note or document contents. RLS isolates firms, not members, so every read and
write here also filters by the signed-in user.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import func, insert, select, tuple_, update
from sqlalchemy.orm import Session

from app.core.db import tenant_session
from app.core.errors import FieldError, ValidationFailedError
from app.core.pagination import DEFAULT_PAGE_SIZE, decode_cursor, encode_cursor
from app.modules.auth.sessions import StaffContext
from app.modules.clients.models import Client
from app.modules.firms.models import Membership
from app.modules.notifications.models import Notification
from app.modules.requests.models import DocumentRequest

NotificationKind = Literal[
    "upload_received",
    "upload_infected",
    "upload_mismatch",
    "upload_unreadable",
    "item_na_proposed",
    "request_complete",
    "recurrence_blocked",
    "recurrence_delayed",
]
MAX_TITLE = 200
MAX_NAME = 80  # each name in a title, so two names and the wording still fit
MAX_READ_IDS = 100


@dataclass(frozen=True)
class NotificationPage:
    items: list[Notification]
    next_cursor: str | None
    unread: int


# --- writing ------------------------------------------------------------------------------------


def notify_request(  # noqa: PLR0913 - the event, its request and who caused it
    db: Session,
    request: DocumentRequest,
    kind: NotificationKind,
    *,
    item_title: str | None = None,
    actor_id: UUID | None = None,
    payload: dict[str, str] | None = None,
) -> int:
    """Notify the request's people of `kind`; returns how many were notified."""
    recipients = _recipients(db, request, actor_id)
    if not recipients:
        return 0
    client = db.execute(
        select(Client.display_name).where(
            Client.firm_id == request.firm_id, Client.id == request.client_id
        )
    ).scalar_one()
    title = _title(kind, _short(client), _short(item_title or ""), _short(request.title))
    link_path = f"/requests/{request.id}"
    details = {"request_id": str(request.id), **(payload or {})}
    # The same unread news again moves to the top instead of adding a row: a client repeating
    # an action cannot bury other alerts. The caller's request or firm lock serialises this.
    repeated = set(
        db.scalars(
            update(Notification)
            .where(
                Notification.firm_id == request.firm_id,
                Notification.user_id.in_(recipients),
                Notification.kind == kind,
                Notification.link_path == link_path,
                Notification.title == title,
                Notification.read_at.is_(None),
            )
            .values(created_at=func.now(), payload=details)
            .returning(Notification.user_id)
            .execution_options(synchronize_session=False)
        )
    )
    new = [
        {
            "firm_id": request.firm_id,
            "user_id": user_id,
            "kind": kind,
            "title": title,
            "link_path": link_path,
            "payload": details,
        }
        for user_id in recipients
        if user_id not in repeated
    ]
    if new:
        db.execute(insert(Notification), new)
    return len(recipients)


def notify_if_completed(
    db: Session, request: DocumentRequest, previous_status: str, actor_id: UUID | None
) -> None:
    """After `recompute_status`: tell the request's people it just became complete."""
    if request.status == "complete" and previous_status != "complete":
        notify_request(db, request, "request_complete", actor_id=actor_id)


def notify_recurrence_waiting(
    db: Session,
    request: DocumentRequest,
    kind: Literal["recurrence_blocked", "recurrence_delayed"],
    period: date,
) -> None:
    """The request after `request` waits for room in the plan or the daily limits. Once per
    `period`, read or not: the caller tries every hour. Call with the series locked."""
    payload = {"period": period.isoformat()}
    told = db.execute(
        select(Notification.id)
        .where(
            Notification.firm_id == request.firm_id,
            Notification.kind == kind,
            Notification.link_path == f"/requests/{request.id}",
            Notification.payload.contains(payload),
        )
        .limit(1)
    ).first()
    if told is None:
        notify_request(db, request, kind, payload=payload)


def _recipients(db: Session, request: DocumentRequest, actor_id: UUID | None) -> list[UUID]:
    """The assignee, or every member when nobody is assigned (or the assignee is being removed
    right now); without the actor."""
    assignee = request.assigned_user_id
    members = _members(db, request.firm_id, assignee) if assignee is not None else []
    if not members:
        members = _members(db, request.firm_id)
    return [user_id for user_id in members if user_id != actor_id]


def _members(db: Session, firm_id: UUID, user_id: UUID | None = None) -> list[UUID]:
    """Current members (or just `user_id`), kept until commit by a key-share lock.

    Callers already hold the request row, and a member's removal takes membership -> request,
    so waiting here could deadlock: rows a removal holds are skipped instead. Those are the
    member being removed and, for that moment, the owners (`firms/members.py` locks them)."""
    query = select(Membership.user_id).where(Membership.firm_id == firm_id)
    if user_id is not None:
        query = query.where(Membership.user_id == user_id)
    return list(
        db.scalars(
            query.order_by(Membership.user_id).with_for_update(
                read=True, key_share=True, skip_locked=True
            )
        )
    )


def _title(kind: NotificationKind, client: str, item: str, request: str) -> str:
    titles = {
        "upload_received": f"{client} uploaded {item}" if item else f"{client} uploaded a file",
        "upload_infected": f"{client}'s file for {item or request} was infected and removed",
        "upload_mismatch": f"{client}'s file for {item or request} may be the wrong document",
        "upload_unreadable": f"{client}'s file for {item or request} could not be read",
        "item_na_proposed": f"{client} says they don't have {item}",
        "request_complete": f"{client}: {request} is complete",
        "recurrence_blocked": f"{client}: the request after {request} is waiting, because your"
        " plan's active clients are all in use",
        "recurrence_delayed": f"{client}: the request after {request} is late, because the"
        " daily sending limit is used up",
    }
    return titles[kind][:MAX_TITLE]


def _short(name: str) -> str:
    name = " ".join(name.split())  # one line
    return name if len(name) <= MAX_NAME else name[: MAX_NAME - 1].rstrip() + "…"


# --- reading ------------------------------------------------------------------------------------


def list_notifications(
    staff: StaffContext,
    *,
    unread_only: bool,
    cursor: str | None,
    limit: int = DEFAULT_PAGE_SIZE,
) -> NotificationPage:
    """Newest first, then id; the unread count is over all of the caller's notifications."""
    with tenant_session(staff.firm_id) as db:
        mine = (Notification.firm_id == staff.firm_id, Notification.user_id == staff.user_id)
        query = select(Notification).where(*mine)
        if unread_only:
            query = query.where(Notification.read_at.is_(None))
        if cursor is not None:
            created, last_id = _decode(cursor)
            query = query.where(
                tuple_(Notification.created_at, Notification.id) < tuple_(created, last_id)
            )
        rows = list(
            db.scalars(
                query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(
                    limit + 1
                )
            )
        )
        unread = db.execute(
            select(func.count())
            .select_from(Notification)
            .where(*mine, Notification.read_at.is_(None))
        ).scalar_one()
        for row in rows:
            db.expunge(row)
    page, more = rows[:limit], len(rows) > limit
    next_cursor = (
        encode_cursor([page[-1].created_at.isoformat(), str(page[-1].id)]) if more else None
    )
    return NotificationPage(page, next_cursor, unread)


def _decode(cursor: str) -> tuple[datetime, UUID]:
    created, last_id = decode_cursor(cursor, 2)
    try:
        return datetime.fromisoformat(created), UUID(last_id)
    except ValueError:
        raise ValidationFailedError(
            [FieldError(field="cursor", code="invalid_cursor", message="Invalid cursor.")]
        ) from None


def mark_read(staff: StaffContext, ids: list[UUID] | None) -> None:
    """Mark the caller's own notifications read (all of them when `ids` is None). Ids that are
    not the caller's are ignored, as if unknown."""
    with tenant_session(staff.firm_id) as db:
        query = update(Notification).where(
            Notification.firm_id == staff.firm_id,
            Notification.user_id == staff.user_id,
            Notification.read_at.is_(None),
        )
        if ids is not None:
            query = query.where(Notification.id.in_(ids))
        db.execute(query.values(read_at=datetime.now(UTC)))
