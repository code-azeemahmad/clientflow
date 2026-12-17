"""The real clamd (docs/testing.md: "one CI job runs real clamd"). Skipped unless
CLAMD_TEST_HOST names a running clamd with its signatures loaded: the `clamav` CI job, or
locally `docker compose -f infra/compose/compose.dev.yml --profile scan up clamav` plus a
published port."""

import os

import pytest

from app.integrations.scanner.base import ScannerError
from app.integrations.scanner.clamav import ClamdScanner
from app.integrations.scanner.fake import EICAR

HOST = os.environ.get("CLAMD_TEST_HOST")  # read at import: the settings fixture clears env
PORT = int(os.environ.get("CLAMD_TEST_PORT", "3310"))

pytestmark = pytest.mark.skipif(HOST is None, reason="CLAMD_TEST_HOST not set (real clamd)")


def _clamd() -> ClamdScanner:
    assert HOST is not None
    return ClamdScanner(HOST, PORT)


def test_real_clamd_flags_eicar() -> None:
    verdict = _clamd().scan([EICAR[:20], EICAR[20:]])  # split across stream chunks

    assert verdict.infected
    assert verdict.signature is not None
    assert "eicar" in verdict.signature.lower()


def test_real_clamd_passes_an_ordinary_pdf() -> None:
    assert not _clamd().scan([b"%PDF-1.7\n%synthetic test document\n%%EOF\n"]).infected


def test_real_clamd_refuses_a_stream_past_its_limit() -> None:
    """StreamMaxLength 30M (infra/clamav/clamd.conf): no verdict, never "clean"."""
    chunk = b"\0" * (1024 * 1024)
    with pytest.raises(ScannerError):
        _clamd().scan(chunk for _ in range(31))
