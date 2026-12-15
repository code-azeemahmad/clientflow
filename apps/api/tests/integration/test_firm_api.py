"""`/firm`, `/firm/members`, `/firm/invites` and `/auth/invites/accept`: real database (app
role, RLS) and Valkey."""

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import cache
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from freezegun import freeze_time
from httpx import Response
from sqlalchemy import Connection, Engine, delete, func, select, update

from app.core.config import get_settings
from app.core.db import system_session, tenant_session
from app.core.errors import ConflictError, ForbiddenError
from app.core.request_context import RequestMeta
from app.core.security import hash_password, hash_token
from app.main import create_app
from app.modules.audit.models import AuditEvent
from app.modules.auth.emails import AuthEmailKind
from app.modules.auth.models import AuthToken, StaffSession, User
from app.modules.auth.sessions import StaffContext
from app.modules.firms import firm_settings, members
from app.modules.firms.models import Firm, Membership
from app.modules.firms.schemas import FirmSettingsUpdate, InviteRequest
from app.workers.tasks import emails as email_tasks
from tests.factories import make_firm, make_membership, make_staff, make_staff_session, make_user
from tests.support import csrf_browser

FIRM = "/api/v1/firm"
MEMBERS = "/api/v1/firm/members"
INVITES = "/api/v1/firm/invites"
ACCEPT = "/api/v1/auth/invites/accept"
LOGIN = "/api/v1/auth/login"
PASSWORD = "correct horse battery staple"  # noqa: S105  # test value
OWNER_EMAIL = "sarah@example.com"
INVITED = "tom@example.com"
INVALID_LINK = (422, "token", "invalid_or_expired")


@cache
def _password_hash() -> str:
    return hash_password(PASSWORD)


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    get_settings.cache_clear()
    return create_app()


@pytest.fixture
def firm_id(db: Connection) -> UUID:
    return make_firm(name="Smith & Co")


@pytest.fixture
def owner_id(firm_id: UUID) -> UUID:
    return make_staff(
        firm_id,
        "owner",
        email=OWNER_EMAIL,
        full_name="Sarah Smith",
        password_hash=_password_hash(),
        email_verified_at=datetime.now(UTC),
    )


@pytest.fixture
def owner(app: FastAPI, firm_id: UUID, owner_id: UUID) -> TestClient:
    return _signed_in(app, firm_id, owner_id)


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr(email_tasks, "enqueue_auth_email", lambda *args: calls.append(args))
    return calls


def _signed_in(app: FastAPI, firm_id: UUID, user_id: UUID, ip: str = "203.0.113.5") -> TestClient:
    """A browser whose session has passed MFA."""
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, user_id, token_hash=hash_token(token), mfa_verified=True)
    browser = csrf_browser(app, ip=ip)
    browser.cookies.set("cf_session", token)
    return browser


def _field_error(response: Response) -> tuple[int, str, str]:
    error = response.json()["errors"][0]
    return response.status_code, error["field"], error["code"]


def _audit(firm_id: UUID, action: str) -> list[dict[str, Any]]:
    with tenant_session(firm_id) as db:
        rows = db.execute(
            select(AuditEvent.metadata_).where(AuditEvent.action == action).order_by(AuditEvent.id)
        ).scalars()
        return list(rows)


def _invite(browser: TestClient, email: str = INVITED, role: str = "staff") -> Response:
    return browser.post(INVITES, json={"email": email, "role": role})


def _link_token(queued: list[tuple[Any, ...]]) -> str:
    found = re.search(r"/invite/([A-Za-z0-9_-]{43})$", queued[-1][2]["link"])
    assert found is not None
    return found.group(1)


def _accept(
    app: FastAPI, token: str, password: str = PASSWORD, full_name: str = "Tom Jones"
) -> Response:
    return csrf_browser(app, ip="198.51.100.20").post(
        ACCEPT, json={"token": token, "full_name": full_name, "password": password}
    )


def _set_firm(firm_id: UUID, **values: Any) -> None:
    with tenant_session(firm_id) as db:
        db.execute(update(Firm).where(Firm.id == firm_id).values(**values))


# --- settings ------------------------------------------------------------------------------------


def test_any_member_can_read_the_settings(app: FastAPI, firm_id: UUID, owner_id: UUID) -> None:
    staff = _signed_in(app, firm_id, make_staff(firm_id, "staff"))

    response = staff.get(FIRM)

    assert response.status_code == 200
    body = response.json()
    assert (body["id"], body["name"], body["retention_months"]) == (str(firm_id), "Smith & Co", 12)
    assert body["plan_code"] == "trial"
    assert "reminder_defaults" not in body


def test_the_owner_changes_only_the_fields_sent(owner: TestClient, firm_id: UUID) -> None:
    response = owner.patch(
        FIRM,
        json={"name": "Smith & Jones", "retention_months": 24, "ai_confidence_threshold": "0.75"},
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["name"], body["retention_months"]) == ("Smith & Jones", 24)
    assert Decimal(body["ai_confidence_threshold"]) == Decimal("0.75")
    assert body["timezone"] == "Europe/London"
    assert _audit(firm_id, "firm.settings_updated") == [
        {"fields": ["ai_confidence_threshold", "name", "retention_months"]}
    ]


def test_an_unchanged_patch_writes_no_audit_event(owner: TestClient, firm_id: UUID) -> None:
    assert owner.patch(FIRM, json={"retention_months": 12, "name": None}).status_code == 200
    assert _audit(firm_id, "firm.settings_updated") == []


def test_a_legacy_timezone_is_stored_under_its_current_name(owner: TestClient) -> None:
    assert owner.patch(FIRM, json={"timezone": "Asia/Calcutta"}).json()["timezone"] == (
        "Asia/Kolkata"
    )


@pytest.mark.parametrize(
    "body",
    [
        {"retention_months": 2},
        {"retention_months": 25},
        {"ai_confidence_threshold": "0.49"},
        {"ai_confidence_threshold": "1.00"},
        {"ai_confidence_threshold": "0.755"},
        {"timezone": "Mars/Olympus"},
        {"name": ""},
        {"name": "visit https://evil.example"},
        {"reminder_defaults": {}},  # P5 (D-30)
        {"plan_code": "firm"},
        {"is_demo": True},
    ],
)
def test_invalid_settings_are_refused(owner: TestClient, body: dict[str, Any]) -> None:
    assert owner.patch(FIRM, json=body).status_code == 422


# --- members -------------------------------------------------------------------------------------


def test_members_lists_this_firm_only_oldest_first(
    owner: TestClient, firm_id: UUID, owner_id: UUID
) -> None:
    # now() is fixed inside the test transaction: give the second member a later join time.
    staff_id = make_user("tom@example.com", full_name="Tom Jones")
    make_membership(firm_id, staff_id, "staff", created_at=datetime.now(UTC) + timedelta(days=1))
    make_staff(make_firm(), "owner", email="elsewhere@example.com")

    items = owner.get(MEMBERS).json()["items"]

    assert items == [
        {
            "user_id": str(owner_id),
            "full_name": "Sarah Smith",
            "email": OWNER_EMAIL,
            "role": "owner",
        },
        {"user_id": str(staff_id), "full_name": "Tom Jones", "email": INVITED, "role": "staff"},
    ]


def test_removing_a_member_ends_their_sessions_in_this_firm_only(
    owner: TestClient, firm_id: UUID
) -> None:
    staff_id = make_staff(firm_id, "staff", email=INVITED)
    other_firm = make_firm()
    make_staff(other_firm, "owner")
    with tenant_session(other_firm) as db:
        db.add(Membership(firm_id=other_firm, user_id=staff_id, role="staff"))
    here = make_staff_session(firm_id, staff_id)
    there = make_staff_session(other_firm, staff_id)

    response = owner.delete(f"{MEMBERS}/{staff_id}")

    assert (response.status_code, response.content) == (204, b"")
    with system_session() as db:
        revoked = dict(
            db.execute(
                select(StaffSession.token_hash, StaffSession.revoked_at.is_not(None)).where(
                    StaffSession.token_hash.in_([here, there])
                )
            ).all()
        )
    assert revoked == {here: True, there: False}
    remaining = [item["user_id"] for item in owner.get(MEMBERS).json()["items"]]
    assert str(staff_id) not in remaining
    assert _audit(firm_id, "member.removed") == [{"email": INVITED, "role": "staff"}]


def test_the_last_owner_cannot_be_removed(owner: TestClient, firm_id: UUID, owner_id: UUID) -> None:
    response = owner.delete(f"{MEMBERS}/{owner_id}")

    assert response.status_code == 409
    assert _audit(firm_id, "member.removed") == []


def test_an_owner_can_leave_when_another_owner_remains(
    owner: TestClient, firm_id: UUID, owner_id: UUID
) -> None:
    make_staff(firm_id, "owner", email="second@example.com")

    assert owner.delete(f"{MEMBERS}/{owner_id}").status_code == 204
    assert owner.get(FIRM).status_code == 401  # their own session ended with the membership


@pytest.mark.parametrize("whose", ["another_firm", "nobody"])
def test_removing_someone_outside_the_firm_is_not_found(owner: TestClient, whose: str) -> None:
    elsewhere = make_firm()
    target = make_staff(elsewhere, "staff") if whose == "another_firm" else uuid4()
    session = make_staff_session(elsewhere, target) if whose == "another_firm" else None

    assert owner.delete(f"{MEMBERS}/{target}").status_code == 404

    if session is not None:  # the other firm's member and session are untouched
        with tenant_session(elsewhere) as db:
            assert db.execute(select(Membership.role)).scalar_one() == "staff"
        with system_session() as db:
            revoked = db.execute(
                select(StaffSession.revoked_at).where(StaffSession.token_hash == session)
            ).scalar_one()
        assert revoked is None


# --- invites -------------------------------------------------------------------------------------


def test_an_invite_stores_a_hashed_7_day_link_and_emails_it(
    owner: TestClient, firm_id: UUID, queued: list[tuple[Any, ...]]
) -> None:
    response = _invite(owner, role="owner")

    assert response.status_code == 201
    assert response.json()["email"] == INVITED
    [(kind, to, context)] = queued
    assert (kind, to) == (AuthEmailKind.MEMBER_INVITE, INVITED)
    assert (context["firm_name"], context["inviter_name"]) == ("Smith & Co", "Sarah Smith")
    with system_session() as db:
        [stored] = db.execute(select(AuthToken).where(AuthToken.purpose == "invite")).scalars()
    assert stored.token_hash == hash_token(_link_token(queued))
    assert (stored.firm_id, stored.email, stored.role, stored.user_id) == (
        firm_id,
        INVITED,
        "owner",
        None,
    )
    assert timedelta(days=6, hours=23) < stored.expires_at - datetime.now(UTC) <= timedelta(days=7)
    assert _audit(firm_id, "member.invited") == [{"email": INVITED, "role": "owner"}]


def test_inviting_the_same_address_again_replaces_the_first_link(
    app: FastAPI, owner: TestClient, queued: list[tuple[Any, ...]]
) -> None:
    _invite(owner)
    first = _link_token(queued)
    assert _invite(owner).status_code == 201  # the replaced invite frees its seat

    assert _field_error(_accept(app, first)) == INVALID_LINK
    assert _accept(app, _link_token(queued)).status_code == 204


def test_inviting_a_member_is_a_conflict(owner: TestClient, queued: list[tuple[Any, ...]]) -> None:
    assert _invite(owner, OWNER_EMAIL.upper()).status_code == 409
    assert queued == []


def test_pending_invites_take_seats(
    owner: TestClient, firm_id: UUID, queued: list[tuple[Any, ...]]
) -> None:
    assert _invite(owner).status_code == 201  # trial: 2 seats, owner + this invite

    response = _invite(owner, "third@example.com")

    assert response.status_code == 402
    assert (response.json()["code"], response.json()["limit"]) == ("plan_limit_exceeded", 2)
    _set_firm(firm_id, plan_code="firm")  # unlimited
    assert _invite(owner, "third@example.com").status_code == 201


def test_an_address_with_an_account_elsewhere_is_invited_like_any_other(
    owner: TestClient, queued: list[tuple[Any, ...]]
) -> None:
    """The owner must not learn which addresses have accounts (D-30)."""
    make_staff(make_firm(), "owner", email=INVITED)

    assert _invite(owner).status_code == 201
    assert len(queued) == 1


def test_an_expired_invite_frees_its_seat(owner: TestClient, queued: list[tuple[Any, ...]]) -> None:
    assert _invite(owner).status_code == 201

    with system_session() as db:  # the clock cannot move: the session would expire too
        db.execute(update(AuthToken).values(expires_at=datetime.now(UTC) - timedelta(minutes=1)))

    assert _invite(owner, "third@example.com").status_code == 201


def test_demo_firms_cannot_invite(owner: TestClient, firm_id: UUID) -> None:
    _set_firm(firm_id, is_demo=True, demo_expires_at=datetime.now(UTC) + timedelta(hours=1))

    assert _invite(owner).status_code == 403


def test_invites_are_limited_per_firm(owner: TestClient, firm_id: UUID, queued: list[Any]) -> None:
    _set_firm(firm_id, plan_code="firm")
    statuses = [_invite(owner, f"person{n}@example.com").status_code for n in range(21)]

    assert statuses == [201] * 20 + [429]


# --- accept --------------------------------------------------------------------------------------


@pytest.fixture
def invite_token(owner: TestClient, queued: list[tuple[Any, ...]]) -> str:
    assert _invite(owner).status_code == 201
    return _link_token(queued)


def test_accepting_creates_a_verified_member_who_can_log_in(
    app: FastAPI, firm_id: UUID, invite_token: str
) -> None:
    response = _accept(app, invite_token)

    assert (response.status_code, response.content) == (204, b"")
    assert "cf_session" not in response.headers.get("set-cookie", "")
    with system_session() as db:
        user = db.execute(select(User).where(User.email == INVITED)).scalar_one()
    assert user.email_verified_at is not None
    assert user.full_name == "Tom Jones"
    with tenant_session(firm_id) as db:
        role = db.execute(select(Membership.role).where(Membership.user_id == user.id)).scalar_one()
    assert role == "staff"
    assert _audit(firm_id, "member.joined") == [{"role": "staff"}]
    login = csrf_browser(app, ip="198.51.100.30").post(
        LOGIN, json={"email": INVITED, "password": PASSWORD}
    )
    assert login.status_code == 200


def test_an_owner_invite_makes_an_owner(
    app: FastAPI, owner: TestClient, firm_id: UUID, queued: list[tuple[Any, ...]]
) -> None:
    assert _invite(owner, role="owner").status_code == 201

    assert _accept(app, _link_token(queued)).status_code == 204

    with tenant_session(firm_id) as db:
        roles = sorted(db.execute(select(Membership.role)).scalars())
    assert roles == ["owner", "owner"]


def test_accept_is_limited_per_ip(app: FastAPI) -> None:
    browser = csrf_browser(app, ip="198.51.100.40")
    body = {"token": "z" * 43, "full_name": "Tom Jones", "password": PASSWORD}

    statuses = [browser.post(ACCEPT, json=body).status_code for _ in range(21)]

    assert statuses == [422] * 20 + [429]


def test_an_invite_works_once(app: FastAPI, invite_token: str) -> None:
    assert _accept(app, invite_token).status_code == 204

    assert _field_error(_accept(app, invite_token)) == INVALID_LINK


def test_an_invite_expires_after_7_days(app: FastAPI, invite_token: str) -> None:
    with freeze_time(datetime.now(UTC) + timedelta(days=7, minutes=1)):
        assert _field_error(_accept(app, invite_token)) == INVALID_LINK


def test_an_address_with_an_account_is_refused_and_the_link_kept(
    app: FastAPI, invite_token: str
) -> None:
    other = make_staff(make_firm(), "owner", email=INVITED)

    response = _accept(app, invite_token)

    assert response.status_code == 409
    with system_session() as db:
        db.execute(update(User).where(User.id == other).values(email="moved@example.com"))
    assert _accept(app, invite_token).status_code == 204


def test_a_weak_password_is_refused_and_the_link_kept(app: FastAPI, invite_token: str) -> None:
    assert _field_error(_accept(app, invite_token, "short")) == (422, "password", "too_short")
    assert _accept(app, invite_token).status_code == 204


def test_accept_rechecks_the_seats(app: FastAPI, firm_id: UUID, invite_token: str) -> None:
    make_staff(firm_id, "staff")  # the seat was taken another way meanwhile

    response = _accept(app, invite_token)

    assert response.status_code == 402
    with system_session() as db:
        used = db.execute(
            select(AuthToken.used_at).where(AuthToken.token_hash == hash_token(invite_token))
        ).scalar_one()
    assert used is None  # the link stays usable once a seat is free


def test_an_invite_to_a_deleted_firm_is_refused(
    app: FastAPI, firm_id: UUID, invite_token: str
) -> None:
    _set_firm(firm_id, deleted_at=datetime.now(UTC))

    assert _field_error(_accept(app, invite_token)) == INVALID_LINK


def test_other_kinds_of_token_are_refused(app: FastAPI, firm_id: UUID, owner_id: UUID) -> None:
    raw = "r" * 43
    with system_session() as db:
        db.add(
            AuthToken(
                purpose="reset_password",
                user_id=owner_id,
                firm_id=firm_id,
                token_hash=hash_token(raw),
                expires_at=datetime.now(UTC) + timedelta(minutes=30),
            )
        )

    assert _field_error(_accept(app, raw)) == INVALID_LINK


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"token": "x", "full_name": "Tom", "password": PASSWORD},
        {"token": "a" * 43, "full_name": "", "password": PASSWORD},
        {"token": "a" * 43, "full_name": "Tom", "password": PASSWORD, "role": "owner"},
    ],
)
def test_accept_rejects_a_malformed_body(app: FastAPI, body: dict[str, Any]) -> None:
    assert csrf_browser(app).post(ACCEPT, json=body).status_code == 422


def test_two_owners_removing_each_other_at_once_leave_one_owner(
    migrated_app: object, superuser_db: Engine, valkey_client: redis.Redis
) -> None:
    """Real commits and two connections: exactly one removal wins, never zero owners."""
    firms = []
    try:
        for attempt in range(10):
            firm = make_firm()
            firms.append(firm)
            first, second = make_staff(firm, "owner"), make_staff(firm, "owner")
            start = threading.Barrier(2)

            def remove(
                pair: tuple[UUID, UUID], firm: UUID = firm, start: threading.Barrier = start
            ) -> str:
                actor, target = pair
                staff = StaffContext(uuid4(), actor, firm, "owner", mfa_verified=True)
                start.wait()
                try:
                    members.remove_member(staff, target, RequestMeta())
                except ConflictError, ForbiddenError:  # last owner, or no longer an owner
                    return "refused"
                return "removed"

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = sorted(pool.map(remove, [(first, second), (second, first)]))

            with tenant_session(firm) as db:
                owners = db.execute(
                    select(func.count()).select_from(Membership).where(Membership.role == "owner")
                ).scalar_one()
            assert (results, owners) == (["refused", "removed"], 1), attempt
    finally:  # committed rows: later tests may count users or firms
        with superuser_db.begin() as connection:
            users = select(Membership.user_id).where(Membership.firm_id.in_(firms))
            user_ids = list(connection.execute(users).scalars())
            connection.execute(delete(Firm).where(Firm.id.in_(firms)))
            connection.execute(delete(User).where(User.id.in_(user_ids)))


# --- an owner removed meanwhile ------------------------------------------------------------------


@pytest.fixture
def removed_owner(owner: TestClient, firm_id: UUID) -> StaffContext:
    """An owner's session context as checked a moment ago, then the owner was removed."""
    second = make_staff(firm_id, "owner", email="second@example.com")
    stale = StaffContext(uuid4(), second, firm_id, "owner", mfa_verified=True)
    assert owner.delete(f"{MEMBERS}/{second}").status_code == 204
    return stale


def test_a_removed_owner_cannot_finish_a_removal(
    firm_id: UUID, owner_id: UUID, removed_owner: StaffContext
) -> None:
    with pytest.raises(ForbiddenError):
        members.remove_member(removed_owner, owner_id, RequestMeta())


def test_a_removed_owner_cannot_finish_an_invite(
    removed_owner: StaffContext, queued: list[tuple[Any, ...]]
) -> None:
    with pytest.raises(ForbiddenError):
        members.invite(removed_owner, InviteRequest(email=INVITED, role="owner"), RequestMeta())
    assert queued == []


def test_a_removed_owner_cannot_finish_a_settings_change(removed_owner: StaffContext) -> None:
    with pytest.raises(ForbiddenError):
        firm_settings.update_settings(
            removed_owner, FirmSettingsUpdate(name="Taken Over Ltd"), RequestMeta()
        )


def test_an_invite_to_a_demo_firm_is_refused_at_accept(
    app: FastAPI, firm_id: UUID, invite_token: str
) -> None:
    _set_firm(firm_id, is_demo=True, demo_expires_at=datetime.now(UTC) + timedelta(hours=1))

    assert _field_error(_accept(app, invite_token)) == INVALID_LINK


def test_the_member_list_is_not_cached(owner: TestClient) -> None:
    assert owner.get(MEMBERS).headers["cache-control"] == "no-store"


@pytest.mark.parametrize("name", ["pay-secure.com Billing", "Visit smith.co.uk"])
def test_names_that_look_like_links_are_refused(owner: TestClient, name: str) -> None:
    assert owner.patch(FIRM, json={"name": name}).status_code == 422
