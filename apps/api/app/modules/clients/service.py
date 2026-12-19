"""Clients of a firm (FR-CLI-01..04). Never imports FastAPI.

Every query runs in `tenant_session(staff.firm_id)` and also filters by `firm_id`; another
firm's client is `404`, the same as a missing one.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import tenant_session
from app.core.errors import FieldError, NotFoundError, ValidationFailedError
from app.core.pagination import decode_cursor, encode_cursor
from app.core.plans import DEMO_MAX_CLIENTS, MAX_CLIENTS
from app.core.request_context import RequestMeta
from app.modules.audit.actions import AuditAction
from app.modules.audit.service import Actor, Entity, record
from app.modules.auth.sessions import StaffContext
from app.modules.clients.errors import (
    ClientArchivedError,
    ClientEmailTakenError,
    ClientLimitError,
    OpenRequestsError,
)
from app.modules.clients.models import Client
from app.modules.clients.schemas import (
    ClientCreate,
    ClientListItem,
    ClientOut,
    ClientPage,
    ClientUpdate,
    ClientWorkspace,
)
from app.modules.dashboard.cache import invalidates_summary
from app.modules.firms.models import Firm
from app.modules.firms.service import firm_today
from app.modules.portal.links import revoke_client_links
from app.modules.requests import service as requests_service

_UNIQUE_EMAIL = "uq_clients_firm_email"


def _like(term: str) -> str:
    """`%term%` with LIKE wildcards in the search term matched literally."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _cursor_key(cursor: str) -> tuple[str, UUID]:
    name, raw_id = decode_cursor(cursor, 2)
    try:
        return name, UUID(raw_id)
    except ValueError:
        raise ValidationFailedError(
            [FieldError(field="cursor", code="invalid_cursor", message="Invalid cursor.")]
        ) from None


def list_clients(
    staff: StaffContext, *, q: str | None, archived: bool, cursor: str | None, limit: int
) -> ClientPage:
    """Live (or archived) clients by name, then id; `q` matches part of the name or email.

    The trigram index serves names only: with the email alternative Postgres filters the
    firm's clients instead (fine at a practice's scale, a few hundred clients).
    """
    firm_id = staff.firm_id
    open_requests = (
        requests_service.open_request_count(firm_id, Client.id).scalar_subquery().label("open")
    )
    query = select(
        Client.id, Client.display_name, Client.email, Client.email_status, open_requests
    ).where(
        Client.firm_id == firm_id,
        Client.archived_at.is_not(None) if archived else Client.archived_at.is_(None),
    )
    term = " ".join((q or "").split())
    if term:
        pattern = _like(term)
        query = query.where(
            or_(
                Client.display_name.ilike(pattern, escape="\\"),
                Client.email.ilike(pattern, escape="\\"),
            )
        )
    if cursor:
        query = query.where(tuple_(Client.display_name, Client.id) > _cursor_key(cursor))
    query = query.order_by(Client.display_name, Client.id).limit(limit + 1)
    with tenant_session(firm_id) as db:
        rows = db.execute(query).all()
    page, more = rows[:limit], len(rows) > limit
    return ClientPage(
        items=[
            ClientListItem(
                id=row.id,
                display_name=row.display_name,
                email=row.email,
                open_requests=row.open,
                email_status=row.email_status,
            )
            for row in page
        ],
        next_cursor=encode_cursor([page[-1].display_name, str(page[-1].id)]) if more else None,
    )


def _save(db: Session, client: Client) -> None:
    """Flush in a savepoint so a duplicate email becomes a clean `409`."""
    try:
        with db.begin_nested():
            db.add(client)
            db.flush()
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) == _UNIQUE_EMAIL:
            raise ClientEmailTakenError from None
        raise


def create_client(staff: StaffContext, data: ClientCreate) -> ClientOut:
    """`409 client_email_taken` or `client_limit_reached`."""
    with tenant_session(staff.firm_id) as db:
        _check_client_cap(db, staff.firm_id)
        client = Client(firm_id=staff.firm_id, **data.model_dump())
        _save(db, client)
        db.refresh(client)
        return ClientOut.model_validate(client)


def _check_client_cap(db: Session, firm_id: UUID) -> None:
    """Clients per firm, archived included (abuse cap, owner 2026-12-15). The firm lock
    serialises creates so the cap holds."""
    is_demo = db.execute(
        select(Firm.is_demo).where(Firm.id == firm_id).with_for_update(key_share=True)
    ).scalar_one()
    limit = DEMO_MAX_CLIENTS if is_demo else MAX_CLIENTS
    count = db.execute(select(func.count()).where(Client.firm_id == firm_id)).scalar_one()
    if count >= limit:
        raise ClientLimitError(f"A practice can have at most {limit} clients.")


def _get(db: Session, firm_id: UUID, client_id: UUID, *, lock: bool = False) -> Client:
    query = select(Client).where(Client.firm_id == firm_id, Client.id == client_id)
    client = db.execute(query.with_for_update() if lock else query).scalar_one_or_none()
    if client is None:
        raise NotFoundError
    return client


def get_workspace(staff: StaffContext, client_id: UUID) -> ClientWorkspace:
    """A client with all their requests, newest first (FR-CLI-04)."""
    with tenant_session(staff.firm_id) as db:
        client = _get(db, staff.firm_id, client_id)
        today = firm_today(db, staff.firm_id)
        return ClientWorkspace(
            client=ClientOut.model_validate(client),
            requests=requests_service.summaries_for_client(db, staff.firm_id, client_id, today),
        )


def update_client(
    staff: StaffContext, client_id: UUID, changes: ClientUpdate, request_meta: RequestMeta
) -> ClientOut:
    """A changed email is audited: it decides where request emails and portal links go."""
    values = changes.model_dump(exclude_unset=True)  # null only reaches nullable fields
    with tenant_session(staff.firm_id) as db:
        client = _get(db, staff.firm_id, client_id, lock=True)
        if client.archived_at is not None:
            raise ClientArchivedError
        old_email = client.email
        for name, value in values.items():
            setattr(client, name, value)
        _save(db, client)
        if client.email.casefold() != old_email.casefold():
            # Links went to the old address: revoke them all (the next email to the
            # client carries a new one).
            revoke_client_links(db, staff.firm_id, client.id, datetime.now(UTC))
            record(
                db,
                staff.firm_id,
                Actor.user(staff.user_id),
                AuditAction.CLIENT_EMAIL_CHANGED,
                Entity("client", client.id),
                metadata={"from": old_email, "to": client.email},
                request_meta=request_meta,
            )
        db.refresh(client)
        return ClientOut.model_validate(client)


@invalidates_summary
def archive_client(
    staff: StaffContext,
    client_id: UUID,
    *,
    cancel_open_requests: bool,
    request_meta: RequestMeta,
) -> ClientOut:
    """Archive a client (frees their email address). Open requests block it unless cancelled
    here (owner 2026-12-15); recurring series stop. Archiving an archived client changes
    nothing."""
    with tenant_session(staff.firm_id) as db:
        client = _get(db, staff.firm_id, client_id, lock=True)
        if client.archived_at is None:
            open_ids = requests_service.lock_open_requests(db, staff.firm_id, client_id)
            if open_ids and not cancel_open_requests:
                raise OpenRequestsError
            requests_service.cancel_requests(db, staff.firm_id, open_ids)
            stopped = requests_service.stop_series(db, staff.firm_id, client_id)
            client.archived_at = datetime.now(UTC)
            db.flush()
            record(
                db,
                staff.firm_id,
                Actor.user(staff.user_id),
                AuditAction.CLIENT_ARCHIVED,
                Entity("client", client.id),
                metadata={
                    "cancelled_request_ids": [str(i) for i in open_ids],
                    "stopped_series_ids": [str(i) for i in stopped],
                },
                request_meta=request_meta,
            )
            db.refresh(client)
        return ClientOut.model_validate(client)
