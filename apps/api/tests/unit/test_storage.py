"""Storage adapters (app/integrations/storage, D-36): one contract for the fake and for the
boto3 adapter under moto, plus what the boto3 adapter signs and how it fails. Whether R2 itself
enforces the signed Content-Length (and honours the copy precondition and GET overrides) is the
manual check in scripts/r2_content_length_check.py (docs/decisions.md).
"""

import hashlib
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import boto3
import pytest
from botocore.config import Config
from botocore.exceptions import EndpointConnectionError, ReadTimeoutError
from botocore.stub import Stubber
from moto import mock_aws

from app.core.config import get_settings
from app.integrations.storage import get_storage, s3compat
from app.integrations.storage.base import (
    ALLOWED_CONTENT_TYPES,
    MAX_OBJECT_BYTES,
    ObjectChangedError,
    ObjectNotFoundError,
    StorageError,
    download_filename,
    staging_key,
)
from app.integrations.storage.fake import FakeStorage
from app.integrations.storage.s3compat import (
    CLIENT_CONFIG,
    S3CompatStorage,
    content_disposition,
)
from app.modules.uploads import models as upload_models

BUCKET = "clientflow-test"
FIVE_MINUTES = timedelta(minutes=5)
PDF = "application/pdf"
R2_ENDPOINT = "https://account.r2.cloudflarestorage.com"
# Dummy credentials: presigning is local computation, nothing is ever sent.
DUMMY_KEY_ID, DUMMY_SIGNING_VALUE = "AKIDEXAMPLE", "example-only"


def _key(firm: str | None = None, request: str | None = None) -> str:
    """A final key, as `uploads.object_key` builds it."""
    return f"firms/{firm or uuid4()}/req/{request or uuid4()}/{uuid4()}"


class _Moto:
    """The boto3 adapter on moto, with `put()` standing in for the browser."""

    def __init__(self) -> None:
        config = CLIENT_CONFIG.merge(Config(region_name="us-east-1"))  # moto needs a region
        self.client = boto3.client("s3", region_name="us-east-1", config=config)
        self.client.create_bucket(Bucket=BUCKET)
        self.storage = S3CompatStorage(self.client, BUCKET)

    def put(self, key: str, data: bytes, content_type: str | None = None) -> None:
        extra = {"ContentType": content_type} if content_type else {}
        self.client.put_object(Bucket=BUCKET, Key=key, Body=data, **extra)


class _Fake:
    def __init__(self) -> None:
        self.storage = FakeStorage()

    def put(self, key: str, data: bytes, content_type: str | None = None) -> None:
        self.storage.put(key, data, content_type)


@pytest.fixture(params=["fake", "s3compat"])
def backend(request: pytest.FixtureRequest) -> Iterator[Any]:
    if request.param == "fake":
        yield _Fake()
        return
    with mock_aws():
        yield _Moto()


# --- the contract (both adapters) ----------------------------------------------------------


def test_head_returns_size_type_and_etag(backend: Any) -> None:
    key = _key()
    backend.put(key, b"%PDF-1.7 hello", PDF)

    info = backend.storage.head(key)

    assert (info.size, info.content_type) == (14, PDF)
    assert info.etag == f'"{hashlib.md5(b"%PDF-1.7 hello", usedforsecurity=False).hexdigest()}"'


def test_head_of_an_untyped_object_reports_the_provider_default(backend: Any) -> None:
    key = _key()
    backend.put(key, b"x")

    assert backend.storage.head(key).content_type == "binary/octet-stream"


def test_head_returns_none_for_a_missing_object(backend: Any) -> None:
    assert backend.storage.head(_key()) is None


def test_copy_moves_the_checked_staging_object_to_its_final_key(backend: Any) -> None:
    final = _key()
    backend.put(staging_key(final), b"%PDF clean", PDF)
    checked = backend.storage.head(staging_key(final))

    backend.storage.copy(staging_key(final), final, if_match=checked.etag)

    assert b"".join(backend.storage.stream(final)) == b"%PDF clean"
    assert backend.storage.head(final).content_type == PDF


def test_copy_refuses_a_staging_object_replaced_after_the_check(backend: Any) -> None:
    """D-36: a second PUT through the same URL must never reach the final key."""
    final = _key()
    backend.put(staging_key(final), b"%PDF clean", PDF)
    checked = backend.storage.head(staging_key(final))
    backend.put(staging_key(final), b"%PDF swapped", PDF)

    with pytest.raises(ObjectChangedError):
        backend.storage.copy(staging_key(final), final, if_match=checked.etag)
    assert backend.storage.head(final) is None


def test_copy_of_a_missing_staging_object_raises_not_found(backend: Any) -> None:
    final = _key()

    with pytest.raises(ObjectNotFoundError):
        backend.storage.copy(staging_key(final), final, if_match='"0"')


def test_copy_only_goes_from_a_staging_key_to_a_final_key(backend: Any) -> None:
    final, other = _key(), _key()
    with pytest.raises(ValueError, match="staging"):
        backend.storage.copy(other, final, if_match='"0"')
    with pytest.raises(ValueError, match="final"):
        backend.storage.copy(staging_key(final), staging_key(other), if_match='"0"')


def test_stream_returns_the_bytes_in_chunks(backend: Any) -> None:
    key = _key()
    data = bytes(range(256)) * 10
    backend.put(key, data)

    with closing(backend.storage.stream(key, chunk_size=1000)) as chunks:
        received = list(chunks)

    assert b"".join(received) == data
    assert max(len(chunk) for chunk in received) <= 1000


def test_stream_is_lazy_and_raises_not_found_on_first_read(backend: Any) -> None:
    chunks = backend.storage.stream(_key())  # opens nothing yet

    with pytest.raises(ObjectNotFoundError):
        next(chunks)


def test_delete_removes_the_object_and_tolerates_a_missing_one(backend: Any) -> None:
    key = _key()
    backend.put(key, b"x")

    backend.storage.delete(key)
    backend.storage.delete(key)

    assert backend.storage.head(key) is None


def test_delete_prefix_removes_only_that_firms_objects(backend: Any) -> None:
    firm, other_firm = str(uuid4()), str(uuid4())
    mine = [_key(firm), _key(firm), staging_key(_key(firm))]
    theirs = _key(other_firm)
    for key in [*mine, theirs]:
        backend.put(key, b"x")

    deleted = backend.storage.delete_prefix(f"firms/{firm}/")

    assert deleted == 3
    assert all(backend.storage.head(key) is None for key in mine)
    assert backend.storage.head(theirs) is not None


def test_delete_prefix_can_remove_one_request_only(backend: Any) -> None:
    firm, request = str(uuid4()), str(uuid4())
    doomed, kept = _key(firm, request), _key(firm)
    backend.put(doomed, b"x")
    backend.put(kept, b"x")

    assert backend.storage.delete_prefix(f"firms/{firm}/req/{request}/") == 1
    assert backend.storage.head(kept) is not None


def test_the_staging_sweep_removes_only_old_staging_objects(backend: Any) -> None:
    final = _key()
    stray = staging_key(_key())
    for key in (final, stray):
        backend.put(key, b"x")

    assert backend.storage.delete_stale_staging(datetime.now(UTC) - timedelta(hours=1)) == 0
    assert backend.storage.delete_stale_staging(datetime.now(UTC) + timedelta(minutes=1)) == 1
    assert backend.storage.head(stray) is None
    assert backend.storage.head(final) is not None  # final objects are never swept


def test_the_staging_sweep_works_through_many_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(s3compat, "DELETE_BATCH", 2)
    with mock_aws():
        moto = _Moto()
        for _ in range(5):
            moto.put(staging_key(_key()), b"x")
        moto.put(_key(), b"x")

        assert moto.storage.delete_stale_staging(datetime.now(UTC) + timedelta(minutes=1)) == 5
        assert moto.client.list_objects_v2(Bucket=BUCKET).get("KeyCount") == 1


def test_a_failed_staging_sweep_is_a_storage_error() -> None:
    storage, stubber = _stubbed()
    stubber.add_client_error("list_objects_v2", "AccessDenied", http_status_code=403)

    with stubber, pytest.raises(StorageError, match="staging sweep failed"):
        storage.delete_stale_staging(datetime.now(UTC))


UUID = str(uuid4())


@pytest.mark.parametrize(
    "prefix",
    [
        "",
        "firms/",
        f"firms/{UUID}",
        f"firms/{'-' * 36}/",
        f"firms/{UUID}/req/",
        f"firms/{UUID}/../",
        f"other/{UUID}/",
        f"firms/{UUID.upper()}/",
    ],
)
def test_delete_prefix_refuses_anything_but_a_firm_or_request_folder(
    backend: Any, prefix: str
) -> None:
    with pytest.raises(ValueError, match="prefix"):
        backend.storage.delete_prefix(prefix)


@pytest.mark.parametrize(
    "key",
    [
        "",
        "firms/a/req/b/c",
        "/" + _key(),
        _key() + "/",
        _key() + ".tmp",
        _key().replace("/req/", "/../"),
        _key().upper(),
    ],
)
def test_keys_outside_the_server_format_are_refused(backend: Any, key: str) -> None:
    storage = backend.storage
    for call in (lambda: storage.head(key), lambda: storage.delete(key)):
        with pytest.raises(ValueError, match="key"):
            call()


def test_presigned_puts_only_target_staging_keys(backend: Any) -> None:
    with pytest.raises(ValueError, match="staging"):
        backend.storage.presign_put(_key(), PDF, 10, FIVE_MINUTES)


@pytest.mark.parametrize("read", ["presign_get", "presign_preview"])
def test_reads_only_come_from_final_keys(backend: Any, read: str) -> None:
    with pytest.raises(ValueError, match="final"):
        getattr(backend.storage, read)(staging_key(_key()), "a.pdf", PDF, FIVE_MINUTES)


@pytest.mark.parametrize("expires", [timedelta(0), timedelta(hours=1, seconds=1)])
def test_presigned_urls_live_between_a_second_and_an_hour(backend: Any, expires: timedelta) -> None:
    with pytest.raises(ValueError, match="1 hour"):
        backend.storage.presign_put(staging_key(_key()), PDF, 1, expires)
    with pytest.raises(ValueError, match="1 hour"):
        backend.storage.presign_get(_key(), "a.pdf", PDF, expires)


@pytest.mark.parametrize("size", [0, MAX_OBJECT_BYTES + 1])
def test_presign_put_refuses_sizes_outside_the_limit(backend: Any, size: int) -> None:
    with pytest.raises(ValueError, match="size"):
        backend.storage.presign_put(staging_key(_key()), PDF, size, FIVE_MINUTES)


@pytest.mark.parametrize("content_type", ["text/html", "image/svg+xml", "application/pdf\r\n"])
def test_only_allow_listed_types_are_signed_or_served(backend: Any, content_type: str) -> None:
    with pytest.raises(ValueError, match="allow-list"):
        backend.storage.presign_put(staging_key(_key()), content_type, 10, FIVE_MINUTES)
    with pytest.raises(ValueError, match="allow-list"):
        backend.storage.presign_get(_key(), "a.pdf", content_type, FIVE_MINUTES)
    with pytest.raises(ValueError, match="allow-list"):
        backend.storage.presign_preview(_key(), "a.pdf", content_type, FIVE_MINUTES)


def test_storage_limits_match_the_uploads_table() -> None:
    assert ALLOWED_CONTENT_TYPES == upload_models.ALLOWED_CONTENT_TYPES
    assert MAX_OBJECT_BYTES == upload_models.MAX_UPLOAD_BYTES


def test_the_fake_records_what_it_presigned() -> None:
    storage = FakeStorage()
    final = _key()

    storage.presign_put(staging_key(final), PDF, 10, FIVE_MINUTES)
    storage.presign_get(final, "statement.html", PDF, timedelta(seconds=60))

    put, get = storage.presigned
    assert (put.method, put.key, put.size, put.expires_seconds) == (
        "PUT",
        staging_key(final),
        10,
        300,
    )
    assert (get.method, get.key, get.filename, get.expires_seconds) == (
        "GET",
        final,
        "statement.pdf",
        60,
    )


# --- download names ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("filename", "content_type", "expected"),
    [
        ("statement.pdf", PDF, "statement.pdf"),
        ("statement.html", PDF, "statement.pdf"),
        ("photo.svg", "image/png", "photo.png"),
        ("scan.JPEG", "image/jpeg", "scan.jpg"),
        ("a.b.exe", PDF, "a.b.pdf"),
        ("no_extension", PDF, "no_extension.pdf"),
        (".hidden", PDF, ".hidden.pdf"),
        ("", PDF, "document.pdf"),
        ("  .pdf", PDF, "document.pdf"),
    ],
)
def test_download_names_carry_the_verified_types_extension(
    filename: str, content_type: str, expected: str
) -> None:
    assert download_filename(filename, content_type) == expected


@pytest.mark.parametrize(
    ("filename", "ascii_name", "utf8_name"),
    [
        ('evil".pdf\r\nX-Injected: 1', "evil_.pdfX-Injected_ 1", "evil%22.pdfX-Injected%3A%201"),
        ("Relevé de compte.pdf", "Relev_ de compte.pdf", "Relev%C3%A9%20de%20compte.pdf"),
        ("../../etc/passwd", "_.._etc_passwd", "..%2F..%2Fetc%2Fpasswd"),
        ("", "document", "document"),
        ("報告.pdf", "__.pdf", "%E5%A0%B1%E5%91%8A.pdf"),
        ("文件", "document", "%E6%96%87%E4%BB%B6"),
    ],
)
def test_content_disposition_never_lets_the_filename_break_the_header(
    filename: str, ascii_name: str, utf8_name: str
) -> None:
    header = content_disposition("attachment", filename)

    assert header == f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{utf8_name}"
    assert all(ch.isprintable() for ch in header)


def test_content_disposition_caps_the_name_and_keeps_the_extension() -> None:
    header = content_disposition("attachment", "a" * 1000 + ".pdf")

    assert len(header) < 400
    assert header.endswith(".pdf")


# --- what the boto3 adapter signs -----------------------------------------------------------


def _r2_storage() -> S3CompatStorage:
    """The production configuration; presigning needs no network."""
    return S3CompatStorage.from_settings(R2_ENDPOINT, DUMMY_KEY_ID, DUMMY_SIGNING_VALUE, BUCKET)


def _query(url: str) -> dict[str, str]:
    return {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}


def test_presign_put_signs_type_and_length_on_a_path_style_url() -> None:
    key = staging_key(_key())

    url = _r2_storage().presign_put(key, PDF, 1234, FIVE_MINUTES)

    parts, query = urlsplit(url), _query(url)
    assert f"{parts.scheme}://{parts.netloc}" == R2_ENDPOINT  # the host the CSP allows
    assert parts.path == f"/{BUCKET}/{key}"
    assert query["X-Amz-SignedHeaders"] == "content-length;content-type;host"
    assert query["X-Amz-Expires"] == "300"
    assert query["X-Amz-Credential"].split("/")[2] == "auto"  # R2 region
    assert not any(name.lower().startswith("x-amz-checksum") for name in query)


def test_presign_get_downloads_an_uncached_attachment_of_the_verified_type() -> None:
    url = _r2_storage().presign_get(_key(), "Bank statement.html", PDF, timedelta(seconds=60))

    query = _query(url)
    assert query["X-Amz-Expires"] == "60"
    assert query["response-content-disposition"] == (
        "attachment; filename=\"Bank statement.pdf\"; filename*=UTF-8''Bank%20statement.pdf"
    )
    assert query["response-content-type"] == PDF
    assert query["response-cache-control"] == "private, no-store"


def test_presign_preview_differs_from_a_download_only_in_its_disposition() -> None:
    storage, key = _r2_storage(), _key()
    args = (key, "Bank statement.html", PDF, timedelta(seconds=60))

    preview, download = _query(storage.presign_preview(*args)), _query(storage.presign_get(*args))

    assert preview["response-content-disposition"] == (
        "inline; filename=\"Bank statement.pdf\"; filename*=UTF-8''Bank%20statement.pdf"
    )
    for name in ("response-content-type", "response-cache-control", "X-Amz-Expires"):
        assert preview[name] == download[name]


# --- errors ---------------------------------------------------------------------------------


def _stubbed() -> tuple[S3CompatStorage, Stubber]:
    client = boto3.client(
        "s3",
        endpoint_url=R2_ENDPOINT,
        aws_access_key_id=DUMMY_KEY_ID,
        aws_secret_access_key=DUMMY_SIGNING_VALUE,
        config=CLIENT_CONFIG,
    )
    return S3CompatStorage(client, BUCKET), Stubber(client)


CALLS: dict[str, Any] = {
    "head_object": lambda s, key: s.head(key),
    "delete_object": lambda s, key: s.delete(key),
    "get_object": lambda s, key: next(s.stream(key)),
    "copy_object": lambda s, key: s.copy(staging_key(key), key, '"0"'),
}


@pytest.mark.parametrize(("method", "call"), CALLS.items(), ids=CALLS.keys())
def test_provider_refusals_become_storage_errors_without_details(method: str, call: Any) -> None:
    storage, stubber = _stubbed()
    stubber.add_client_error(method, "InternalError", "secret provider detail", 500)
    key = _key()

    with stubber, pytest.raises(StorageError) as raised:
        call(storage, key)

    assert type(raised.value) is StorageError
    assert "secret provider detail" not in str(raised.value)
    assert key not in str(raised.value)


class _UnreachableClient:
    """Every call fails the way botocore does when the endpoint cannot be reached."""

    def __getattr__(self, name: str) -> Any:
        def fail(*args: Any, **kwargs: Any) -> Any:
            raise EndpointConnectionError(endpoint_url=R2_ENDPOINT)

        return fail


@pytest.mark.parametrize(
    "call",
    [
        lambda s: s.head(_key()),
        lambda s: s.delete(_key()),
        lambda s: next(s.stream(_key())),
        lambda s: s.copy(staging_key(key := _key()), key, '"0"'),
        lambda s: s.delete_prefix(f"firms/{uuid4()}/"),
        lambda s: s.presign_put(staging_key(_key()), PDF, 1, FIVE_MINUTES),
        lambda s: s.presign_get(_key(), "a.pdf", PDF, FIVE_MINUTES),
        lambda s: s.presign_preview(_key(), "a.pdf", PDF, FIVE_MINUTES),
    ],
    ids=[
        "head",
        "delete",
        "stream",
        "copy",
        "delete_prefix",
        "presign_put",
        "presign_get",
        "presign_preview",
    ],
)
def test_an_unreachable_provider_becomes_a_storage_error(call: Any) -> None:
    storage = S3CompatStorage(_UnreachableClient(), BUCKET)

    with pytest.raises(StorageError) as raised:
        call(storage)

    assert R2_ENDPOINT not in str(raised.value)


def test_a_failed_cleanup_after_a_mismatched_copy_still_reports_the_change() -> None:
    storage, stubber = _stubbed()
    key = _key()
    stubber.add_response("copy_object", {"CopyObjectResult": {"ETag": '"swapped"'}})
    stubber.add_client_error("delete_object", "InternalError", "", 500)

    with stubber, pytest.raises(ObjectChangedError) as raised:
        storage.copy(staging_key(key), key, '"checked"')

    assert isinstance(raised.value.__cause__, StorageError)


def test_stream_never_reads_a_staging_object(backend: Any) -> None:
    key = staging_key(_key())
    backend.put(key, b"unchecked")

    with pytest.raises(ValueError, match="final"):
        next(backend.storage.stream(key))


def test_copy_sends_the_precondition_to_the_provider() -> None:
    storage, stubber = _stubbed()
    key = _key()
    stubber.add_response(
        "copy_object",
        {"CopyObjectResult": {"ETag": '"v1"'}},
        {
            "Bucket": BUCKET,
            "Key": key,
            "CopySource": {"Bucket": BUCKET, "Key": staging_key(key)},
            "CopySourceIfMatch": '"v1"',
            "MetadataDirective": "COPY",
        },
    )

    with stubber:
        storage.copy(staging_key(key), key, '"v1"')

    stubber.assert_no_pending_responses()


def test_a_copy_of_another_version_is_deleted_even_if_the_provider_ignored_the_precondition() -> (
    None
):
    storage, stubber = _stubbed()
    key = _key()
    stubber.add_response("copy_object", {"CopyObjectResult": {"ETag": '"swapped"'}})
    stubber.add_response("delete_object", {}, {"Bucket": BUCKET, "Key": key})

    with stubber, pytest.raises(ObjectChangedError):
        storage.copy(staging_key(key), key, '"checked"')

    stubber.assert_no_pending_responses()


def test_a_precondition_failure_on_copy_means_the_object_changed() -> None:
    storage, stubber = _stubbed()
    stubber.add_client_error("copy_object", "PreconditionFailed", "", 412)
    key = _key()

    with stubber, pytest.raises(ObjectChangedError):
        storage.copy(staging_key(key), key, '"stale"')


def test_a_partial_bulk_delete_is_an_error() -> None:
    storage, stubber = _stubbed()
    prefix = f"firms/{uuid4()}/"
    stubber.add_response("list_objects_v2", {"Contents": [{"Key": _key()}]})
    stubber.add_response("delete_objects", {"Errors": [{"Key": "k", "Code": "AccessDenied"}]})

    with stubber, pytest.raises(StorageError, match="could not be deleted"):
        storage.delete_prefix(prefix)


def test_delete_prefix_works_through_many_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(s3compat, "DELETE_BATCH", 2)
    firm = str(uuid4())
    with mock_aws():
        moto = _Moto()
        for _ in range(5):
            moto.put(_key(firm), b"x")

        deleted = moto.storage.delete_prefix(f"firms/{firm}/")

        assert deleted == 5
        assert moto.client.list_objects_v2(Bucket=BUCKET).get("KeyCount") == 0


# --- stream releases its connection ---------------------------------------------------------


class _Body:
    def __init__(self, chunks: list[bytes], fail_after: int | None = None) -> None:
        self.chunks, self.fail_after, self.closed = chunks, fail_after, False

    def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
        for index, chunk in enumerate(self.chunks):
            if index == self.fail_after:
                raise ReadTimeoutError(endpoint_url=R2_ENDPOINT)
            yield chunk

    def close(self) -> None:
        self.closed = True


class _BodyClient:
    def __init__(self, body: _Body) -> None:
        self.body = body

    def get_object(self, **kwargs: Any) -> dict[str, Any]:
        return {"Body": self.body}


def _streaming(body: _Body) -> S3CompatStorage:
    return S3CompatStorage(_BodyClient(body), BUCKET)


def test_stream_closes_the_body_when_read_to_the_end() -> None:
    body = _Body([b"a", b"b"])

    assert list(_streaming(body).stream(_key())) == [b"a", b"b"]
    assert body.closed


def test_stream_closes_the_body_when_the_reader_stops_early() -> None:
    body = _Body([b"a", b"b", b"c"])

    with closing(_streaming(body).stream(_key())) as chunks:
        next(chunks)

    assert body.closed


def test_stream_turns_a_read_failure_into_a_storage_error_and_closes() -> None:
    body = _Body([b"a", b"b"], fail_after=1)

    with pytest.raises(StorageError, match="read failed"):
        list(_streaming(body).stream(_key()))
    assert body.closed


def test_a_stream_that_is_never_read_opens_nothing() -> None:
    client = _BodyClient(_Body([b"a"]))
    calls: list[str] = []
    client.get_object = lambda **kwargs: calls.append("get") or {"Body": _Body([])}  # type: ignore[method-assign]

    S3CompatStorage(client, BUCKET).stream(_key()).close()

    assert calls == []


# --- adapter selection ----------------------------------------------------------------------


def test_get_storage_is_fake_by_default() -> None:
    assert isinstance(get_storage(), FakeStorage)


def test_get_storage_builds_the_r2_adapter_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "STORAGE_BACKEND": "s3compat",
        "S3_ENDPOINT_URL": R2_ENDPOINT,
        "S3_ACCESS_KEY_ID": DUMMY_KEY_ID,
        "S3_SECRET_ACCESS_KEY": DUMMY_SIGNING_VALUE,
        "S3_BUCKET": BUCKET,
    }.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()

    storage = get_storage()

    assert isinstance(storage, S3CompatStorage)
    assert storage is get_storage()  # one client per process
    url = storage.presign_put(staging_key(_key()), "image/png", 10, FIVE_MINUTES)
    assert urlsplit(url).netloc == "account.r2.cloudflarestorage.com"


@pytest.mark.parametrize("code", ["404", "NotFound", "NoSuchBucket"])
def test_a_404_on_delete_is_not_taken_for_a_deleted_object(code: str) -> None:
    """A wrong endpoint or bucket: the object may remain, so the cleanup must not stamp it."""
    storage, stubber = _stubbed()
    stubber.add_client_error("delete_object", code, "not here", 404)

    with stubber, pytest.raises(StorageError):
        storage.delete(_key())
