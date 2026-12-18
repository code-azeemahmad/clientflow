"""Manual check of R2 behaviour the upload design relies on (docs/security.md §6, D-36,
"Items to verify" in docs/decisions.md):

1. Does R2 enforce the Content-Type and Content-Length signed into a presigned PUT?
2. Does it refuse a copy whose source no longer matches `CopySourceIfMatch`? (The adapter also
   checks the copy result's ETag, so D-36 holds either way; this tells us which layer acts.)
3. Does a presigned GET honour the response overrides (disposition, type, cache-control)?

Run against the dev bucket only, with the app's S3 variables in the environment:

    cd apps/api && uv run python scripts/r2_content_length_check.py

Objects go under `firms/00000000-0000-0000-0000-000000000000/` and are deleted at the end.
URLs and credentials are never printed. Record the output in docs/decisions.md and progress.md.
"""

import os
import sys
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import httpx

API_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_ROOT))  # `app` when run as a script (pytest sets this itself)

from app.integrations.storage.base import StorageError, staging_key  # noqa: E402
from app.integrations.storage.s3compat import S3CompatStorage  # noqa: E402

DEV_BUCKET = "clientflow-dev"
FIRM = "00000000-0000-0000-0000-000000000000"
PREFIX = f"firms/{FIRM}/"
SIGNED_SIZE = 1024
PDF = "application/pdf"
EXPIRES = timedelta(minutes=5)
TIMEOUT = httpx.Timeout(30)
REQUIRED = ("S3_ENDPOINT_URL", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "S3_BUCKET")

# (case, body size, Content-Type sent)
PUT_CASES = [
    ("exact size and type", SIGNED_SIZE, PDF),
    ("one byte larger", SIGNED_SIZE + 1, PDF),
    ("much larger (4x)", SIGNED_SIZE * 4, PDF),
    ("one byte smaller", SIGNED_SIZE - 1, PDF),
    ("other Content-Type", SIGNED_SIZE, "text/html"),
]


def _storage() -> S3CompatStorage:
    if os.environ.get("APP_ENV") == "production":
        sys.exit("refusing to run with APP_ENV=production")
    missing = [name for name in REQUIRED if not os.environ.get(name)]
    if missing:
        sys.exit(f"set {', '.join(missing)}")
    if os.environ["S3_BUCKET"] != DEV_BUCKET:
        sys.exit(f"refusing to run: S3_BUCKET must be the dev bucket {DEV_BUCKET!r}")
    return S3CompatStorage.from_settings(
        os.environ["S3_ENDPOINT_URL"],
        os.environ["S3_ACCESS_KEY_ID"],
        os.environ["S3_SECRET_ACCESS_KEY"],
        DEV_BUCKET,
    )


def _final_key() -> str:
    return f"firms/{FIRM}/req/{uuid4()}/{uuid4()}"


def _put(storage: S3CompatStorage, key: str, body: bytes, content_type: str = PDF) -> int:
    url = storage.presign_put(key, PDF, SIGNED_SIZE, EXPIRES)
    return httpx.put(
        url, content=body, headers={"Content-Type": content_type}, timeout=TIMEOUT
    ).status_code


def _put_case(storage: S3CompatStorage, size: int, content_type: str) -> str:
    key = staging_key(_final_key())
    status = _put(storage, key, b"0" * size, content_type)
    stored = storage.head(key)
    return f"HTTP {status}, " + ("nothing stored" if stored is None else f"stored {stored.size} B")


def _copy_case(storage: S3CompatStorage) -> str:
    final = _final_key()
    _put(storage, staging_key(final), b"1" * SIGNED_SIZE)
    checked = storage.head(staging_key(final))
    _put(storage, staging_key(final), b"2" * SIGNED_SIZE)  # the swap D-36 must stop
    if checked is None or checked.etag is None:
        return "no object or ETag after the first PUT"
    response = storage._client.copy_object(  # raw call: see what R2 does
        Bucket=DEV_BUCKET,
        Key=final,
        CopySource={"Bucket": DEV_BUCKET, "Key": staging_key(final)},
        CopySourceIfMatch=checked.etag,
    )
    return f"R2 ignored the precondition (copied ETag {response['CopyObjectResult']['ETag']})"


def _get_case(storage: S3CompatStorage) -> str:
    final = _final_key()
    _put(storage, staging_key(final), b"%PDF-1.7 " + b"0" * (SIGNED_SIZE - 9))
    checked = storage.head(staging_key(final))
    if checked is None or checked.etag is None:
        return "no object after the PUT"
    storage.copy(staging_key(final), final, checked.etag)
    url = storage.presign_get(final, "statement.html", PDF, timedelta(seconds=60))
    headers = httpx.get(url, timeout=TIMEOUT).headers
    return (
        f"content-disposition={headers.get('content-disposition')!r}, "
        f"content-type={headers.get('content-type')!r}, "
        f"cache-control={headers.get('cache-control')!r}"
    )


def _error_code(error: Exception) -> str:
    response = getattr(error, "response", None)  # botocore ClientError
    return str(response.get("Error", {}).get("Code", "")) if isinstance(response, dict) else ""


def _report(name: str, case: Callable[[], str]) -> None:
    try:
        result = case()
    except httpx.HTTPError as error:
        result = f"connection error: {type(error).__name__}"
    except Exception as error:  # report every case, keep going
        result = f"{type(error).__name__} {_error_code(error)}".strip()
    print(f"- {name}: {result}")


def main() -> None:
    storage = _storage()
    print(f"1. Presigned PUT signed for Content-Type {PDF}, Content-Length {SIGNED_SIZE}")
    for name, size, content_type in PUT_CASES:
        _report(
            f"{name} (sent {size} B, {content_type})",
            lambda s=size, t=content_type: _put_case(storage, s, t),
        )
    print("2. Copy with a stale CopySourceIfMatch (expected: PreconditionFailed)")
    _report("copy after a swap", lambda: _copy_case(storage))
    print(
        "3. Presigned GET overrides (expected: attachment statement.pdf, application/pdf, no-store)"
    )
    _report("download", lambda: _get_case(storage))
    try:
        print(f"cleanup: deleted {storage.delete_prefix(PREFIX)} object(s)")
    except StorageError as error:
        print(f"cleanup failed ({type(error).__name__}): delete {PREFIX} by hand")


if __name__ == "__main__":
    main()
