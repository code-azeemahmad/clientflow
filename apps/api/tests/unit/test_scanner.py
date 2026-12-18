"""Scanner adapters: the clamd INSTREAM protocol against a stand-in server, and the fake."""

import socket
import struct
import threading
from collections.abc import Callable, Iterator

import pytest

from app.integrations.scanner.base import ScannerError, infected
from app.integrations.scanner.clamav import ClamdScanner, parse_reply
from app.integrations.scanner.fake import EICAR, EICAR_SIGNATURE, FakeScanner


def _read_stream(conn: socket.socket) -> tuple[bytes, list[int]]:
    """The command and the streamed bytes as clamd would read them; chunk sizes too."""
    file = conn.makefile("rb")
    command = file.read(len(b"zINSTREAM\0"))
    data, sizes = b"", []
    while (size := struct.unpack(">I", file.read(4))[0]) != 0:
        sizes.append(size)
        data += file.read(size)
    return command + data, sizes


class _Clamd:
    """One-connection clamd stand-in: records what it got, answers `reply`."""

    def __init__(self, answer: Callable[[bytes], bytes]) -> None:
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.received, self.sizes = b"", list[int]()
        self.thread = threading.Thread(target=self._serve, args=(answer,), daemon=True)
        self.thread.start()

    def _serve(self, answer: Callable[[bytes], bytes]) -> None:
        conn, _ = self.server.accept()
        with conn:
            self.received, self.sizes = _read_stream(conn)
            conn.sendall(answer(self.received))
        self.server.close()


@pytest.fixture
def clamd() -> Iterator[Callable[[Callable[[bytes], bytes]], _Clamd]]:
    servers: list[_Clamd] = []

    def start(answer: Callable[[bytes], bytes]) -> _Clamd:
        servers.append(_Clamd(answer))
        return servers[-1]

    yield start
    for server in servers:
        server.thread.join(timeout=5)


def test_clamd_gets_the_whole_stream_in_8_kb_length_prefixed_chunks(clamd: Callable) -> None:
    server = clamd(lambda _: b"stream: OK\0")
    data = b"%PDF" + b"x" * 20_000

    verdict = ClamdScanner("127.0.0.1", server.port).scan([data[:5], data[5:]])

    server.thread.join(timeout=5)
    assert not verdict.infected
    assert server.received == b"zINSTREAM\0" + data
    assert max(server.sizes) <= 8 * 1024


def test_clamd_found_is_infected_with_its_signature(clamd: Callable) -> None:
    server = clamd(lambda _: b"stream: Eicar-Test-Signature FOUND\0")

    verdict = ClamdScanner("127.0.0.1", server.port).scan([b"anything"])

    assert verdict == infected("Eicar-Test-Signature")


@pytest.mark.parametrize(
    "reply",
    [
        b"INSTREAM size limit exceeded. ERROR\0",
        b"",
        b"stream: something odd\0",
        b"OK\0",
        b"stream: OK",  # cut short before the NUL
    ],
)
def test_anything_but_ok_or_found_is_no_verdict(reply: bytes) -> None:
    with pytest.raises(ScannerError):
        parse_reply(reply)


def test_an_unreachable_clamd_is_no_verdict() -> None:
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]  # closed again below: nothing listens there

    with pytest.raises(ScannerError, match="unreachable"):
        ClamdScanner("127.0.0.1", port, timeout=2).scan([b"x"])


def test_a_signature_is_cut_to_printable_ascii() -> None:
    verdict = infected("Bad\x1b[31mSig" + chr(0x202E) + "x" * 300)

    assert verdict.signature is not None
    assert verdict.signature.startswith("Bad[31mSig")
    assert len(verdict.signature) == 200


@pytest.mark.parametrize("split", [0, 1, 30, len(EICAR) - 1])
def test_the_fake_finds_eicar_across_chunk_boundaries(split: int) -> None:
    data = b"%PDF-1.7 " + EICAR + b" trailing"
    at = len(b"%PDF-1.7 ") + split

    verdict = FakeScanner().scan([data[:at], data[at:]])

    assert verdict == infected(EICAR_SIGNATURE)


def test_the_fake_finds_ordinary_files_clean() -> None:
    scanner = FakeScanner()

    assert not scanner.scan([b"%PDF-1.7 ", b"hello"]).infected
    assert scanner.scanned == [14]
