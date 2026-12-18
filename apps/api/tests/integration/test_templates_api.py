"""`GET /doc-types` and the system templates a new firm starts with (T3.2)."""

from uuid import UUID, uuid4

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, select

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.request_context import RequestMeta
from app.core.security import hash_token
from app.main import create_app
from app.modules.firms import service as firms_service
from app.modules.templates.models import ChecklistTemplate, TemplateItem
from app.seed import catalog
from tests.factories import make_firm, make_staff, make_staff_session, make_user
from tests.support import csrf_browser

DOC_TYPES = "/api/v1/doc-types"


@pytest.fixture
def app(db: Connection, valkey_client: redis.Redis) -> FastAPI:
    get_settings.cache_clear()
    return create_app()


def _signed_in(app: FastAPI) -> TestClient:
    firm_id = make_firm()
    user_id = make_staff(firm_id)
    token = uuid4().hex + uuid4().hex[:11]
    make_staff_session(firm_id, user_id, token_hash=hash_token(token), mfa_verified=True)
    browser = csrf_browser(app)
    browser.cookies.set("cf_session", token)
    return browser


def test_doc_types_lists_the_catalogue(app: FastAPI) -> None:
    response = _signed_in(app).get(DOC_TYPES)

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["code"] for item in items] == [d.code for d in catalog.doc_types()]
    assert {"code": "p60", "label": "P60 (end of year certificate)", "country": "GB"} in items
    assert {"code": "other", "label": "Other document", "country": None} in items


# --- provision_firm copies the system templates ---------------------------------------------


def _provision() -> UUID:
    firm_id, owner_id = uuid4(), make_user()
    with tenant_session(firm_id) as db:
        firms_service.provision_firm(
            db,
            firm_id,
            name="Smith & Co",
            country="GB",
            timezone="Europe/London",
            owner_id=owner_id,
            request_meta=RequestMeta(ip="203.0.113.5", user_agent="pytest"),
        )
    return firm_id


def _templates(firm_id: UUID) -> dict[str, list[tuple[int, str, str, bool, bool]]]:
    """Template name -> its items as (position, title, doc type, required, allow_multiple)."""
    with tenant_session(firm_id) as db:
        rows = db.execute(
            select(ChecklistTemplate.name, TemplateItem)
            .join(TemplateItem, TemplateItem.template_id == ChecklistTemplate.id)
            .order_by(ChecklistTemplate.name, TemplateItem.position)
        ).all()
    copied: dict[str, list[tuple[int, str, str, bool, bool]]] = {}
    for name, item in rows:
        copied.setdefault(name, []).append(
            (item.position, item.title, item.expected_doc_type, item.required, item.allow_multiple)
        )
    return copied


@pytest.mark.usefixtures("db")
def test_a_new_firm_gets_its_own_copy_of_the_three_system_templates() -> None:
    firm_id = _provision()

    copied = _templates(firm_id)

    assert copied == {
        template.name: [
            (position, i.title, i.expected_doc_type, i.required, i.allow_multiple)
            for position, i in enumerate(template.items)
        ]
        for template in catalog.system_templates()
    }
    assert len(copied) == 3


@pytest.mark.usefixtures("db")
def test_each_firm_gets_separate_template_rows() -> None:
    firm_a, firm_b = _provision(), _provision()

    with tenant_session(firm_a) as db:
        ids_a = set(db.execute(select(ChecklistTemplate.id)).scalars())
    with tenant_session(firm_b) as db:
        ids_b = set(db.execute(select(ChecklistTemplate.id)).scalars())

    assert len(ids_a) == len(ids_b) == 3
    assert ids_a.isdisjoint(ids_b)
