"""Malware scanning. `get_scanner()` returns the adapter selected by `SCANNER_BACKEND`."""

from functools import cache

from app.core.config import get_settings
from app.integrations.scanner.base import Scanner
from app.integrations.scanner.clamav import ClamdScanner
from app.integrations.scanner.fake import FakeScanner


@cache
def get_scanner() -> Scanner:
    settings = get_settings()
    if settings.scanner_backend == "fake":
        return FakeScanner()
    if settings.clamd_host is None:
        # Settings validation refuses this at startup; never fall back to the fake.
        raise RuntimeError("SCANNER_BACKEND=clamav needs CLAMD_HOST")
    return ClamdScanner(settings.clamd_host, settings.clamd_port)
