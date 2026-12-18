"""In-memory storage for tests and for running without a bucket (`STORAGE_BACKEND=fake`).

Behaves like the S3 adapter: same key, type, size and expiry guards, quoted MD5 ETags, copy
preconditions, a lazy `stream()`. Presigned URLs point at an unroutable host; tests stand in
for the browser PUT with `put()`. State lives in one process: the API and a worker never
share it.
"""

import hashlib
from collections.abc import Generator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, urlencode

from app.integrations.storage.base import (
    STREAM_CHUNK_BYTES,
    ObjectChangedError,
    ObjectInfo,
    ObjectNotFoundError,
    checked_content_type,
    checked_expiry,
    checked_final_key,
    checked_key,
    checked_prefix,
    checked_size,
    checked_staging_key,
    download_filename,
    is_staging_key,
)

FAKE_HOST = "https://storage.invalid"
PROVIDER_DEFAULT_TYPE = "binary/octet-stream"  # what S3 reports for an untyped object


@dataclass(frozen=True)
class PresignedRequest:
    """What a test can assert about a presigned URL."""

    method: str
    key: str
    expires_seconds: int
    content_type: str | None = None
    size: int | None = None
    filename: str | None = None  # the download name, extension already forced
    inline: bool = False  # a preview, not a download


@dataclass
class _StoredObject:
    data: bytes
    content_type: str
    modified: datetime = field(default_factory=lambda: datetime.now(UTC), compare=False)

    @property
    def etag(self) -> str:
        return f'"{hashlib.md5(self.data, usedforsecurity=False).hexdigest()}"'


@dataclass
class FakeStorage:
    objects: dict[str, _StoredObject] = field(default_factory=dict)
    presigned: list[PresignedRequest] = field(default_factory=list)

    def put(
        self,
        key: str,
        data: bytes,
        content_type: str | None = None,
        modified: datetime | None = None,
    ) -> None:
        """Test helper: what the browser's PUT would store (`modified`: when, for sweeps)."""
        stored = _StoredObject(data, content_type or PROVIDER_DEFAULT_TYPE)
        if modified is not None:
            stored.modified = modified
        self.objects[checked_key(key)] = stored

    def _url(self, request: PresignedRequest) -> str:
        self.presigned.append(request)
        query = urlencode({"method": request.method, "expires": request.expires_seconds})
        return f"{FAKE_HOST}/{quote(request.key)}?{query}"

    def presign_put(
        self, staging_key: str, content_type: str, size: int, expires: timedelta
    ) -> str:
        request = PresignedRequest(
            method="PUT",
            key=checked_staging_key(staging_key),
            content_type=checked_content_type(content_type),
            size=checked_size(size),
            expires_seconds=checked_expiry(expires),
        )
        return self._url(request)

    def presign_get(
        self, final_key: str, filename: str, content_type: str, expires: timedelta
    ) -> str:
        return self._presign_read(final_key, filename, content_type, expires, inline=False)

    def presign_preview(
        self, final_key: str, filename: str, content_type: str, expires: timedelta
    ) -> str:
        return self._presign_read(final_key, filename, content_type, expires, inline=True)

    def _presign_read(
        self, final_key: str, filename: str, content_type: str, expires: timedelta, *, inline: bool
    ) -> str:
        request = PresignedRequest(
            method="GET",
            key=checked_final_key(final_key),
            content_type=checked_content_type(content_type),
            filename=download_filename(filename, content_type),
            expires_seconds=checked_expiry(expires),
            inline=inline,
        )
        return self._url(request)

    def head(self, key: str) -> ObjectInfo | None:
        stored = self.objects.get(checked_key(key))
        if stored is None:
            return None
        return ObjectInfo(size=len(stored.data), content_type=stored.content_type, etag=stored.etag)

    def copy(self, source_key: str, final_key: str, if_match: str) -> None:
        checked_final_key(final_key)
        stored = self.objects.get(checked_staging_key(source_key))
        if stored is None:
            raise ObjectNotFoundError("no such object")
        if stored.etag != if_match:
            raise ObjectChangedError("the source changed since it was checked")
        self.objects[final_key] = _StoredObject(stored.data, stored.content_type)

    def delete(self, key: str) -> None:
        self.objects.pop(checked_key(key), None)

    def stream(self, key: str, chunk_size: int = STREAM_CHUNK_BYTES) -> Generator[bytes]:
        stored = self.objects.get(checked_final_key(key))
        if stored is None:
            raise ObjectNotFoundError("no such object")
        data = stored.data
        for start in range(0, len(data), chunk_size):
            yield data[start : start + chunk_size]

    def delete_stale_staging(self, before: datetime) -> int:
        doomed = [
            key
            for key, stored in self.objects.items()
            if is_staging_key(key) and stored.modified < before
        ]
        for key in doomed:
            del self.objects[key]
        return len(doomed)

    def delete_prefix(self, prefix: str) -> int:
        checked_prefix(prefix)
        doomed = [key for key in self.objects if key.startswith(prefix)]
        for key in doomed:
            del self.objects[key]
        return len(doomed)
