"""In-process scanner for tests and local runs (`SCANNER_BACKEND=fake`): flags the EICAR test
string anywhere in the stream, across chunk boundaries, and finds everything else clean.
Never used in production (docs/deployment.md)."""

from collections.abc import Iterable
from dataclasses import dataclass, field

from app.integrations.scanner.base import CLEAN, ScanVerdict, infected

# The standard antivirus test file, assembled at import so this source file is not itself
# flagged by scanners on developer machines.
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}" + b"$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!" + b"$H+H*"
EICAR_SIGNATURE = "Eicar-Test-Signature"


@dataclass
class FakeScanner:
    scanned: list[int] = field(default_factory=list)  # bytes per scan, for tests

    def scan(self, chunks: Iterable[bytes]) -> ScanVerdict:
        tail, total, found = b"", 0, False
        for chunk in chunks:
            window = tail + chunk
            found = found or EICAR in window
            tail = window[-(len(EICAR) - 1) :]
            total += len(chunk)
        self.scanned.append(total)
        return infected(EICAR_SIGNATURE) if found else CLEAN
