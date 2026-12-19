"""AI results as staff and clients see them (T6.4): the request detail, `GET /review-queue`,
`POST /uploads/{id}/revalidate` and the portal's warnings. Real database (app role, RLS)."""

import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, insert, update

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.plans import DEMO_MAX_AI_CHECKS
from app.core.security import hash_token, new_token
from app.main import create_app
from app.modules.classification import queueing
from app.modules.classification.models import Classification
from app.modules.clients.models import Client
from app.modules.firms.models import Firm
from app.modules.requests.models import DocumentRequest, RequestItem
from app.modules.uploads.models import Upload, object_key
from app.workers.tasks import classification as tasks
from tests.factories import (
    make_classification,
    make_client,
    make_firm,
    make_portal_link,
    make_portal_session,
    make_request,
    make_request_item,
    make_staff,
    make_staff_session,
    make_upload,
)
from tests.support import csrf_browser

API = "/api/v1"
QUEUE = f"{API}/review-queue"
NOW = datetime.now(UTC)
Q1 = {"period_start": date(2026, 1, 1), "period_end": date(2026, 3, 31)}


@dataclass(frozen=True)
class Env:
    app: FastAPI
    firm_id: UUID
    staff_id: UUID
    client_id: UUID
    request_id: UUID
    staff: TestClient

    def item(self, position: int = 0, **values: Any) -> UUID:
        fields = {"status": "received", "expected_doc_type": "bank_statement"} | values
        return make_request_item(self.firm_id, self.request_id, position, **fields)

    def clean(self, item_id: UUID | None, hours_ago: float = 1, **values: Any) -> UUID:
        fields = {"status": "clean", "scanned_at": NOW - timedelta(hours=hours_ago)} | values
        return make_upload(self.firm_id, self.request_id, item_id, **fields)

    def result(self, upload_id: UUID, decision: str, *codes: str, **values: Any) -> UUID:
        return make_classification(
            self.firm_id, upload_id, decision=decision, reason_codes=list(codes), **values
        )

    def queue(self, **params: Any) -> dict[str, Any]:
        response = self.staff.get(QUEUE, params=params)
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body

    def set(self, model: Any, **values: Any) -> None:
        with tenant_session(self.firm_id) as db:
            db.execute(update(model).values(**values))

    def portal_file(self) -> dict[str, Any]:
        """The only file of the request's only item, as the client sees it."""
        raw, token_hash = new_token()
        link_id = make_portal_link(self.firm_id, self.request_id)
        make_portal_session(self.firm_id, self.request_id, token_hash=token_hash, link_id=link_id)
        browser = csrf_browser(self.app)
        browser.cookies.set("cf_portal", raw)
        [item] = browser.get(f"{API}/portal/request").json()["items"]
        [file] = item["uploads"]
        return dict(file)


@pytest.fixture
def env(db: Connection, valkey_client: redis.Redis) -> Env:
    get_settings.cache_clear()
    app = create_app()
    firm_id = make_firm()
    staff_id = make_staff(firm_id, "staff")
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, staff_id, token_hash=hash_token(token), mfa_verified=True)
    staff = csrf_browser(app)
    staff.cookies.set("cf_session", token)
    client_id = make_client(firm_id, display_name="Jane Smith")
    request_id = make_request(firm_id, client_id, staff_id, status="in_progress", **Q1)
    return Env(app, firm_id, staff_id, client_id, request_id, staff)


# --- the request detail ---------------------------------------------------------------------------


def _ai_checks(env: Env) -> list[Any]:
    body = env.staff.get(f"{API}/requests/{env.request_id}").json()
    return [upload["ai_check"] for upload in body["uploads"]]


def test_the_request_shows_the_newest_result(env: Env) -> None:
    upload_id = env.clean(env.item())
    env.result(upload_id, "error", "provider_unavailable", created_at=NOW - timedelta(hours=1))
    env.result(
        upload_id, "mismatch", "wrong_period", period_start=date(2025, 1, 1), reasons="Jane Roe"
    )

    [check] = _ai_checks(env)

    assert (check["decision"], check["reason_codes"]) == ("mismatch", ["wrong_period"])
    assert (check["doc_type"], check["period_start"]) == ("bank_statement", "2025-01-01")
    assert check["confidence"] == 0.95
    assert not {"reasons", "model", "provider", "cost_usd"} & set(check)


def test_a_file_without_a_current_result_says_so(env: Env) -> None:
    env.clean(env.item(0))
    moved = env.clean(env.item(1, expected_doc_type="payslip"))
    env.result(moved, "verified")  # checked as a bank statement (D-47)

    assert _ai_checks(env) == [None, None]


def test_a_file_under_no_item_keeps_the_result_of_its_own_check(env: Env) -> None:
    env.item()
    env.result(env.clean(None), "verified", expected_doc_type=None)

    assert _ai_checks(env)[0]["decision"] == "verified"


# --- the review queue -----------------------------------------------------------------------------


def test_problems_come_first_then_the_longest_waiting(env: Env) -> None:
    ids = {name: env.item(n, title=name) for n, name in enumerate(["new", "old", "bad", "blurry"])}
    env.clean(ids["new"], hours_ago=1)
    env.result(env.clean(ids["old"], hours_ago=50), "needs_review", "low_confidence")
    env.result(env.clean(ids["bad"], hours_ago=2), "mismatch", "wrong_type")
    env.result(env.clean(ids["blurry"], hours_ago=3), "unreadable", "unreadable")

    body = env.queue()

    assert [row["item"]["title"] for row in body["items"]] == ["blurry", "bad", "old", "new"]
    assert [row["has_problem"] for row in body["items"]] == [True, True, False, False]
    assert body["next_cursor"] is None
    first = body["items"][0]
    assert first["client"] == {"id": str(env.client_id), "display_name": "Jane Smith"}
    assert (first["request"]["id"], first["request"]["period_end"]) == (
        str(env.request_id),
        "2026-03-31",
    )
    assert first["uploads"][0]["ai_check"]["decision"] == "unreadable"


def test_only_items_waiting_in_open_requests_are_listed(env: Env) -> None:
    for position, status in enumerate(["missing", "accepted", "rejected", "not_applicable"]):
        env.item(position, status=status)
    proposed = env.item(4, status="na_proposed", status_note="I have no loan")
    closed = make_request(env.firm_id, env.client_id, env.staff_id, status="cancelled")
    make_request_item(env.firm_id, closed, status="received")

    [row] = env.queue()["items"]

    assert (row["item"]["id"], row["uploads"]) == (str(proposed), [])


def test_a_superseded_or_outdated_problem_does_not_jump_the_queue(env: Env) -> None:
    fixed, moved = env.item(0), env.item(1, expected_doc_type="payslip")
    upload_id = env.clean(fixed)
    env.result(upload_id, "mismatch", "wrong_type", created_at=NOW - timedelta(hours=1))
    env.result(upload_id, "verified")
    env.result(env.clean(moved), "mismatch", "wrong_type")
    env.result(env.clean(fixed, status="deleted", deleted_at=NOW), "mismatch", "wrong_type")

    assert [row["has_problem"] for row in env.queue()["items"]] == [False, False]


def test_the_queue_is_paged_without_gaps_or_repeats(env: Env) -> None:
    for position in range(5):
        upload_id = env.clean(env.item(position), hours_ago=3)  # the same moment: the id decides
        if position < 2:
            env.result(upload_id, "mismatch", "wrong_type")
    whole = [row["item"]["id"] for row in env.queue()["items"]]

    seen: list[str] = []
    params: dict[str, Any] = {"limit": 2}
    while True:
        page = env.queue(**params)
        seen += [row["item"]["id"] for row in page["items"]]
        if page["next_cursor"] is None:
            break
        params["cursor"] = page["next_cursor"]

    assert seen == whole
    assert len(seen) == 5


@pytest.mark.parametrize(
    "params", [{"cursor": "nonsense"}, {"limit": 0}, {"limit": 101}, {"status": "received"}]
)
def test_a_bad_query_is_refused(env: Env, params: dict[str, Any]) -> None:
    assert env.staff.get(QUEUE, params=params).status_code == 422


def test_the_queue_is_private_to_the_firm_and_needs_a_session(env: Env) -> None:
    other = make_firm()
    other_staff = make_staff(other)
    request_id = make_request(other, make_client(other), other_staff, status="in_progress")
    make_request_item(other, request_id, status="received")

    response = env.staff.get(QUEUE)

    assert response.json() == {"items": [], "next_cursor": None}
    assert response.headers["cache-control"] == "no-store"
    assert csrf_browser(env.app).get(QUEUE).status_code == 401


# --- check again ----------------------------------------------------------------------------------


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr(tasks, "enqueue_validation", lambda *ids: calls.append(ids) or True)
    return calls


def _revalidate(env: Env, upload_id: UUID) -> tuple[int, str | None]:
    response = env.staff.post(f"{API}/uploads/{upload_id}/revalidate")
    return response.status_code, response.json().get("code")


def test_staff_can_check_a_file_again(env: Env, queued: list[tuple[Any, ...]]) -> None:
    checked, unchecked = env.clean(env.item(0)), env.clean(env.item(1))
    old = env.result(checked, "error", "check_failed")

    response = env.staff.post(f"{API}/uploads/{checked}/revalidate")

    assert (response.status_code, response.json()) == (
        202,
        {"status": "queued", "upload_id": str(checked)},
    )
    assert _revalidate(env, unchecked) == (202, None)
    assert queued == [(env.firm_id, checked, old), (env.firm_id, unchecked, None)]


def test_a_check_that_cannot_run_is_refused(env: Env, queued: list[tuple[Any, ...]]) -> None:
    item_id = env.item()
    upload_id = env.clean(item_id)

    assert _revalidate(env, env.clean(item_id, status="scanning")) == (409, "upload_not_clean")
    assert _revalidate(env, uuid4())[0] == 404
    env.set(Firm, is_demo=True, demo_expires_at=NOW + timedelta(1), demo_ai_used=DEMO_MAX_AI_CHECKS)
    assert _revalidate(env, upload_id) == (409, "demo_ai_limit")
    env.set(Firm, ai_enabled=False)
    assert _revalidate(env, upload_id) == (409, "ai_checks_off")
    env.set(DocumentRequest, status="cancelled")
    assert _revalidate(env, upload_id) == (409, "request_closed")
    assert queued == []


def test_checks_asked_for_by_hand_count_towards_the_firm_limit(
    env: Env, queued: list[tuple[Any, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(queueing, "AI_CHECKS_PER_FIRM_HOURLY_RATE", "2/h")
    first, second, third = (env.clean(env.item(position)) for position in range(3))
    queueing.queue_automatic_check(env.firm_id, first)

    assert _revalidate(env, second) == (202, None)
    assert _revalidate(env, third) == (429, "rate_limited")
    assert len(queued) == 2


def test_one_file_is_checked_again_once_a_minute(env: Env, queued: list[tuple[Any, ...]]) -> None:
    first, second = env.clean(env.item(0)), env.clean(env.item(1))

    assert _revalidate(env, first) == (202, None)
    assert _revalidate(env, first) == (429, "rate_limited")
    assert _revalidate(env, second) == (202, None)
    assert len(queued) == 2


def test_a_check_that_could_not_be_queued_says_so(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tasks, "enqueue_validation", lambda *_ids: False)

    assert _revalidate(env, env.clean(env.item())) == (503, "upstream_unavailable")


# --- the portal -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("decision", "code", "values", "warning"),
    [
        (
            "mismatch",
            "wrong_type",
            {"doc_type": "payslip"},
            "This looks like “Payslip”, but we asked for “Bank statement”.",
        ),
        (
            "mismatch",
            "wrong_type",
            {"doc_type": "other"},
            "This doesn't look like the document we asked for: Bank statement.",
        ),
        (
            "mismatch",
            "wrong_period",
            {"period_start": date(2025, 1, 1), "period_end": date(2025, 3, 31)},
            "This seems to cover 1 Jan 2025 to 31 Mar 2025; we need 1 Jan 2026 to 31 Mar 2026.",
        ),
        (
            "mismatch",
            "wrong_period",
            {"period_end": date(2025, 3, 31)},
            "This seems to cover 31 Mar 2025; we need 1 Jan 2026 to 31 Mar 2026.",
        ),
        (
            "mismatch",
            "name_mismatch",
            {},
            "We couldn't match the name on this document. Please check it's the right one.",
        ),
        (
            "unreadable",
            "unreadable",
            {"doc_type": None},
            "We couldn't read this file clearly. Please upload a sharper photo or the original "
            "PDF.",
        ),
        (
            "unreadable",
            "password_protected",
            {"doc_type": None},
            "This PDF needs a password to open. Please upload a copy without one.",
        ),
    ],
)
def test_the_client_sees_a_friendly_warning(
    env: Env, decision: str, code: str, values: dict[str, Any], warning: str
) -> None:
    upload_id = env.clean(env.item())
    env.result(upload_id, decision, code, reasons="Model text", **values)

    file = env.portal_file()

    assert (file["state"], file["warning"]) == ("warning", warning)
    assert set(file) == {"id", "filename", "state", "removable", "warning"}


@pytest.mark.parametrize("decision", ["verified", "needs_review", "error"])
def test_the_client_is_not_told_of_our_own_doubts(env: Env, decision: str) -> None:
    env.result(env.clean(env.item()), decision, "low_confidence")

    file = env.portal_file()

    assert (file["state"], file["warning"]) == ("looks_good", None)


@pytest.mark.parametrize(
    ("item_status", "state"), [("accepted", "accepted"), ("rejected", "rejected_by_staff")]
)
def test_a_decision_by_staff_ends_the_warning(env: Env, item_status: str, state: str) -> None:
    env.result(env.clean(env.item(status=item_status)), "mismatch", "wrong_type")

    file = env.portal_file()

    assert (file["state"], file["warning"]) == (state, None)


@pytest.mark.parametrize(
    ("seconds_ago", "ai_enabled", "state"),
    [(5, True, "checking"), (90, True, "looks_good"), (5, False, "looks_good")],
)
def test_a_file_shows_as_checking_for_a_minute_at_most(
    env: Env, seconds_ago: int, ai_enabled: bool, state: str
) -> None:
    env.set(Firm, ai_enabled=ai_enabled)
    env.clean(env.item(), scanned_at=datetime.now(UTC) - timedelta(seconds=seconds_ago))

    assert env.portal_file()["state"] == state


# --- speed ----------------------------------------------------------------------------------------

BUSY_REQUESTS = 300  # a client each, as the dashboard test
P95_LIMIT_SECONDS = 0.3  # NFR-04
TIMED_CALLS = 20


@pytest.mark.slow
def test_the_queue_is_fast_for_a_busy_firm(env: Env) -> None:
    """3,000 items, 2,400 files with two results each; 800 items are waiting. The seeded rows are
    never committed, so Postgres plans without statistics: slower than in production."""
    clients, requests, items, uploads, results = [], [], [], [], []
    for n in range(BUSY_REQUESTS):
        client_id, request_id = uuid4(), uuid4()
        clients.append({"id": client_id, "display_name": f"C{n}", "email": f"c{n}@example.test"})
        requests.append(
            {
                "id": request_id,
                "client_id": client_id,
                "created_by": env.staff_id,
                "title": f"R{n}",
                "due_date": date(2026, 4, 1),
                "status": "complete" if n % 3 == 0 else "in_progress",
            }
        )
        for position in range(10):
            item_id = uuid4()
            items.append(
                {
                    "id": item_id,
                    "request_id": request_id,
                    "position": position,
                    "title": f"I{position}",
                    "expected_doc_type": "bank_statement",
                    "status": ["received", "accepted", "missing"][position % 3 if position else 0],
                }
            )
            if position >= 8:
                continue
            upload_id = uuid4()
            uploads.append(
                {
                    "id": upload_id,
                    "request_id": request_id,
                    "item_id": item_id,
                    "uploaded_by_kind": "client",
                    "object_key": object_key(env.firm_id, request_id, upload_id),
                    "original_filename": "a.pdf",
                    "declared_content_type": "application/pdf",
                    "size_bytes": 1,
                    "status": "clean",
                    "scanned_at": NOW - timedelta(minutes=n),
                }
            )
            results += [
                {
                    "upload_id": upload_id,
                    "provider": "fake",
                    "model": "fake-1",
                    "prompt_version": "v1",
                    "expected_doc_type": "bank_statement",
                    "decision": decision,
                    "created_at": NOW - timedelta(minutes=age),
                }
                for age, decision in ((5, "mismatch"), (1, "mismatch" if n % 5 else "verified"))
            ]
    with tenant_session(env.firm_id) as db:
        for model, rows in (
            (Client, clients),
            (DocumentRequest, requests),
            (RequestItem, items),
            (Upload, uploads),
            (Classification, results),
        ):
            db.execute(insert(model), [row | {"firm_id": env.firm_id} for row in rows])
    timings = []
    env.queue()  # warm up

    for _ in range(TIMED_CALLS):
        started = time.perf_counter()
        body = env.queue()
        timings.append(time.perf_counter() - started)

    assert len(body["items"]) == 50
    p95 = sorted(timings)[int(TIMED_CALLS * 0.95) - 1]
    assert p95 < P95_LIMIT_SECONDS, f"p95 {p95 * 1000:.0f} ms"
