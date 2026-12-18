"""The object storage contract (docs/architecture.md §7, docs/security.md §6, D-36).

Keys are server-generated: an upload's final key is `firms/{firm_id}/req/{request_id}/{id}`
(`uploads.object_key`), and the browser only ever PUTs to its staging key
(`{object_key}.incoming`). `/complete` copies the checked staging object to the final key, so
no presigned URL can write to an object that has been, or will be, scanned (D-36).

Presigned URLs are bearer credentials: never log or store them. Error messages carry no URL,
key or provider text; the chained cause (`raise … from`) can, so tracebacks go only to the
scrubbed log/Sentry path, never to a response.
"""

import re
from collections.abc import Generator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

MAX_PRESIGN_EXPIRY = timedelta(hours=1)
STREAM_CHUNK_BYTES = 64 * 1024
STAGING_SUFFIX = ".incoming"
# Keep in step with app/modules/uploads/models.py (tests/unit/test_storage.py checks it).
ALLOWED_CONTENT_TYPES = ("application/pdf", "image/jpeg", "image/png")
MAX_OBJECT_BYTES = 25 * 1024 * 1024
EXTENSIONS = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png"}

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_FINAL_KEY = re.compile(rf"firms/{_UUID}/req/{_UUID}/{_UUID}")
_STAGING_KEY = re.compile(rf"firms/{_UUID}/req/{_UUID}/{_UUID}{re.escape(STAGING_SUFFIX)}")
# Bulk deletes: a firm's folder (demo cleanup) or one request's folder (retention purge).
_PREFIX = re.compile(rf"firms/{_UUID}/(?:req/{_UUID}/)?")


@dataclass(frozen=True)
class ObjectInfo:
    size: int
    content_type: str | None
    etag: str | None  # as the provider returns it (quoted); pins a copy to this version


class StorageError(Exception):
    """The storage provider failed or refused the call."""


class ObjectNotFoundError(StorageError):
    """No object under that key."""


class ObjectChangedError(StorageError):
    """The source object is no longer the version that was checked (ETag mismatch)."""


def checked_key(key: str) -> str:
    """A final or staging key in the server format; anything else is a bug."""
    if not (_FINAL_KEY.fullmatch(key) or _STAGING_KEY.fullmatch(key)):
        raise ValueError("invalid object key")
    return key


def checked_final_key(key: str) -> str:
    if not _FINAL_KEY.fullmatch(key):
        raise ValueError("expected a final object key")
    return key


def is_staging_key(key: str) -> bool:
    return _STAGING_KEY.fullmatch(key) is not None


def checked_staging_key(key: str) -> str:
    if not _STAGING_KEY.fullmatch(key):
        raise ValueError("presigned PUTs only target staging keys")
    return key


def staging_key(final_key: str) -> str:
    return checked_final_key(final_key) + STAGING_SUFFIX


def checked_prefix(prefix: str) -> str:
    if not _PREFIX.fullmatch(prefix):
        raise ValueError("prefix must be firms/{firm_id}/ or firms/{firm_id}/req/{request_id}/")
    return prefix


def checked_expiry(expires: timedelta) -> int:
    seconds = int(expires.total_seconds())
    if not 1 <= seconds <= MAX_PRESIGN_EXPIRY.total_seconds():
        raise ValueError("presigned URLs live between 1 second and 1 hour")
    return seconds


def checked_content_type(content_type: str) -> str:
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise ValueError("content type outside the allow-list")
    return content_type


def checked_size(size: int) -> int:
    if not 1 <= size <= MAX_OBJECT_BYTES:
        raise ValueError("size must be between 1 byte and 25 MiB")
    return size


def download_filename(filename: str, content_type: str) -> str:
    """The client's name with the extension of the verified type: a file named
    `statement.html` that is really a PDF downloads as `statement.pdf`."""
    extension = EXTENSIONS[checked_content_type(content_type)]
    stem = filename.rsplit(".", 1)[0] if "." in filename.lstrip(".") else filename
    return f"{stem.strip()}{extension}" if stem.strip() else f"document{extension}"


class StorageClient(Protocol):
    def presign_put(
        self, staging_key: str, content_type: str, size: int, expires: timedelta
    ) -> str:
        """URL for one browser PUT to a staging key. Content-Type and Content-Length are
        signed; whether the provider enforces the length is not guaranteed, so `head()`
        before `copy()` is the check."""
        ...

    def head(self, key: str) -> ObjectInfo | None:
        """Size, type and ETag of a stored object, or None if there is none."""
        ...

    def copy(self, source_key: str, final_key: str, if_match: str) -> None:
        """Server-side copy of the checked staging object to its final key. Raises
        `ObjectChangedError` if the source is no longer version `if_match` (re-PUT since
        `head()`), `ObjectNotFoundError` if it is gone."""
        ...

    def presign_get(
        self, final_key: str, filename: str, content_type: str, expires: timedelta
    ) -> str:
        """URL that downloads a final object as an attachment: the name gets the extension of
        the verified `content_type`, which the response also carries; never cached."""
        ...

    def presign_preview(
        self, final_key: str, filename: str, content_type: str, expires: timedelta
    ) -> str:
        """As `presign_get`, but the browser shows the file (`inline`). Only for allow-listed
        types, which the response carries: the storage host never serves HTML or SVG."""
        ...

    def delete(self, key: str) -> None:
        """Delete one object; deleting a missing key is not an error."""
        ...

    def stream(self, key: str, chunk_size: int = STREAM_CHUNK_BYTES) -> Generator[bytes]:
        """A final object's bytes in chunks (never a staging object's). Lazy: nothing is
        opened until the first chunk is read; `ObjectNotFoundError` is raised then. Use
        `with contextlib.closing(...)` so the connection is released if you stop early."""
        ...

    def delete_prefix(self, prefix: str) -> int:
        """Delete every object under a firm's or a request's folder; returns how many."""
        ...

    def delete_stale_staging(self, before: datetime) -> int:
        """Delete every staging object (`*.incoming`, any firm) last written before `before`;
        returns how many. One is only needed between its PUT and `/complete`, but a presigned
        PUT can land one again for its whole lifetime, even after the row is gone (D-36)."""
        ...
