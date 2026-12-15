"""One TOTP code sent twice at the same moment. Real commits and two database connections,
which the rolled-back `db` fixture cannot provide."""

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pyotp
import pytest
import redis

from app.core.config import get_settings
from app.core.errors import ValidationFailedError
from app.core.request_context import RequestMeta
from app.core.security import hash_password, new_field_encryption_key
from app.modules.auth import login, mfa, sessions
from app.modules.auth.schemas import LoginRequest
from tests.factories import make_firm, make_staff

PASSWORD = "correct horse battery staple"  # noqa: S105  # test value
ATTEMPTS = 10


def _submit(start: threading.Barrier, staff: sessions.StaffContext, code: str) -> str:
    start.wait(timeout=10)
    try:
        mfa.verify(staff, code, RequestMeta())
    except ValidationFailedError:
        return "refused"
    return "passed"


def test_one_totp_code_sent_twice_at_once_passes_only_once(
    migrated_app: object, valkey_client: redis.Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FIELD_ENCRYPTION_KEY", new_field_encryption_key())
    get_settings.cache_clear()
    password_hash = hash_password(PASSWORD)
    firm_id = make_firm()
    for attempt in range(ATTEMPTS):
        email = f"race-{uuid4().hex}@example.com"
        make_staff(
            firm_id, email=email, password_hash=password_hash, email_verified_at=datetime.now(UTC)
        )
        data = LoginRequest.model_validate({"email": email, "password": PASSWORD})
        both = []
        for _ in range(2):
            logged_in = login.log_in(data, RequestMeta(), client="203.0.113.9")
            staff = sessions.resolve(logged_in.token)
            assert staff is not None
            both.append(staff)
        found = re.search(r"secret=([A-Z2-7]{32})", mfa.enroll(both[0]).otpauth_uri)
        assert found is not None
        code = pyotp.TOTP(found.group(1)).now()
        start = threading.Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = sorted(pool.map(_submit, [start, start], both, [code, code]))

        assert results == ["passed", "refused"], f"attempt {attempt}"
