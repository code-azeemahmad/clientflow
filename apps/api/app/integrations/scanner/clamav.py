"""clamd over TCP with `zINSTREAM` (clamd(8)): each chunk goes as a 4-byte big-endian length
then the bytes, a zero length ends the stream, and clamd answers one NUL-terminated line:
`stream: OK`, `stream: <signature> FOUND` or `... ERROR` (for instance past StreamMaxLength,
infra/clamav/clamd.conf). Only an explicit OK is clean: anything else is no verdict."""

import socket
import struct
from collections.abc import Iterable

from app.integrations.scanner.base import CLEAN, ScannerError, ScanVerdict, infected

CHUNK_BYTES = 8 * 1024
TIMEOUT_SECONDS = 60.0  # per socket operation; a 25 MB file takes a few seconds
MAX_REPLY_BYTES = 1024
_COMMAND = b"zINSTREAM\0"
_PREFIX, _SUFFIX = "stream: ", " FOUND"


class ClamdScanner:
    def __init__(self, host: str, port: int, timeout: float = TIMEOUT_SECONDS) -> None:
        self.host, self.port, self.timeout = host, port, timeout

    def scan(self, chunks: Iterable[bytes]) -> ScanVerdict:
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
                sock.sendall(_COMMAND)
                for chunk in chunks:
                    for start in range(0, len(chunk), CHUNK_BYTES):
                        piece = chunk[start : start + CHUNK_BYTES]
                        sock.sendall(struct.pack(">I", len(piece)) + piece)
                sock.sendall(struct.pack(">I", 0))
                reply = _read_reply(sock)
        except OSError as error:  # refused, reset (clamd closes early past its limit), timeout
            raise ScannerError(f"clamd unreachable: {type(error).__name__}") from error
        return parse_reply(reply)


def _read_reply(sock: socket.socket) -> bytes:
    reply = b""
    while b"\0" not in reply and len(reply) < MAX_REPLY_BYTES:
        part = sock.recv(MAX_REPLY_BYTES)
        if not part:
            break
        reply += part
    return reply


def parse_reply(reply: bytes) -> ScanVerdict:
    if b"\0" not in reply:  # cut short: even a leading "OK" may be the start of "... FOUND"
        raise ScannerError("incomplete reply from clamd")
    line = reply.split(b"\0", 1)[0].decode("ascii", errors="replace").strip()
    if line == f"{_PREFIX}OK":
        return CLEAN
    if line.startswith(_PREFIX) and line.endswith(_SUFFIX):
        return infected(line[len(_PREFIX) : -len(_SUFFIX)])
    raise ScannerError(f"no verdict from clamd: {line[:100]!r}")
