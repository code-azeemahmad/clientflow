"""Malware scanner contract (docs/security.md §5). Adapters see bytes only: no keys, names or
ids, so nothing about a document can reach the scanner's logs."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

MAX_SIGNATURE_CHARS = 200  # fits uploads.scan_result (500)


class ScannerError(Exception):
    """The scanner could not give a verdict (down, timed out, refused the stream)."""


@dataclass(frozen=True)
class ScanVerdict:
    infected: bool
    signature: str | None = None  # e.g. "Eicar-Test-Signature", only when infected


CLEAN = ScanVerdict(infected=False)


def infected(signature: str) -> ScanVerdict:
    """A verdict with the signature name cut to printable ASCII (it is stored and shown)."""
    printable = "".join(char for char in signature if char.isascii() and char.isprintable())
    return ScanVerdict(infected=True, signature=printable[:MAX_SIGNATURE_CHARS] or "unknown")


class Scanner(Protocol):
    def scan(self, chunks: Iterable[bytes]) -> ScanVerdict:
        """Scan a whole stream. Raises `ScannerError` when there is no verdict; an error
        from `chunks` itself (storage) is not caught."""
        ...
