"""S3-compatible storage (Cloudflare R2 in production) through boto3.

Path-style URLs (`https://<account>.r2.cloudflarestorage.com/<bucket>/<key>`) keep browser
PUTs on the one host the CSP allows. Checksums only when an operation requires them: the
boto3 ≥ 1.36 defaults add checksum parameters some S3-compatible services reject.
"""

from collections.abc import Generator
from datetime import datetime, timedelta
from typing import Any, Literal
from urllib.parse import quote

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.integrations.storage.base import (
    STREAM_CHUNK_BYTES,
    ObjectChangedError,
    ObjectInfo,
    ObjectNotFoundError,
    StorageError,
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

DELETE_BATCH = 1000  # DeleteObjects limit
FIRMS_PREFIX = "firms/"
# A sweep lists the whole bucket (1 class A op per 1000 objects); past this many pages it stops
# and the next run goes on: well past the free tier's 10 GB of documents at ~1 MB each.
MAX_SWEEP_PAGES = 200
_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})
_CHANGED_CODES = frozenset({"412", "PreconditionFailed"})
_FALLBACK_STEM = "document"
_MAX_FILENAME_CHARS = 150

CLIENT_CONFIG = Config(
    signature_version="s3v4",
    region_name="auto",
    s3={"addressing_style": "path"},
    request_checksum_calculation="when_required",
    response_checksum_validation="when_required",
    connect_timeout=5,
    read_timeout=30,
    retries={"max_attempts": 3, "mode": "standard"},
)


def content_disposition(kind: Literal["attachment", "inline"], filename: str) -> str:
    """`kind` with an ASCII fallback name and the UTF-8 name (RFC 6266/8187). The client
    chose the name: quotes, separators and control characters never reach the header."""
    name = "".join(ch for ch in filename if ch.isprintable()).strip()[-_MAX_FILENAME_CHARS:]
    ascii_name = "".join(
        ch if ch.isascii() and (ch.isalnum() or ch in "._- ") else "_" for ch in name
    ).strip(" .")
    if not ascii_name.strip("_."):
        ascii_name = _FALLBACK_STEM
    utf8_name = quote(name or _FALLBACK_STEM, safe="")
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{utf8_name}"


def _code(error: ClientError) -> str:
    return str(error.response.get("Error", {}).get("Code"))


class S3CompatStorage:
    def __init__(self, client: Any, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    @classmethod
    def from_settings(
        cls, endpoint_url: str, access_key_id: str, secret_access_key: str, bucket: str
    ) -> S3CompatStorage:
        client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            config=CLIENT_CONFIG,
        )
        return cls(client, bucket)

    def _presign(self, method: str, params: dict[str, Any], expires: timedelta) -> str:
        seconds = checked_expiry(expires)
        try:
            url: str = self._client.generate_presigned_url(
                method, Params={"Bucket": self._bucket, **params}, ExpiresIn=seconds
            )
        except (BotoCoreError, ClientError) as error:
            raise StorageError("could not presign the request") from error
        return url

    def presign_put(
        self, staging_key: str, content_type: str, size: int, expires: timedelta
    ) -> str:
        params = {
            "Key": checked_staging_key(staging_key),
            "ContentType": checked_content_type(content_type),
            "ContentLength": checked_size(size),
        }
        return self._presign("put_object", params, expires)

    def presign_get(
        self, final_key: str, filename: str, content_type: str, expires: timedelta
    ) -> str:
        return self._presign_read("attachment", final_key, filename, content_type, expires)

    def presign_preview(
        self, final_key: str, filename: str, content_type: str, expires: timedelta
    ) -> str:
        return self._presign_read("inline", final_key, filename, content_type, expires)

    def _presign_read(
        self,
        kind: Literal["attachment", "inline"],
        final_key: str,
        filename: str,
        content_type: str,
        expires: timedelta,
    ) -> str:
        params = {
            "Key": checked_final_key(final_key),
            "ResponseContentDisposition": content_disposition(
                kind, download_filename(filename, content_type)
            ),
            "ResponseContentType": checked_content_type(content_type),
            "ResponseCacheControl": "private, no-store",
        }
        return self._presign("get_object", params, expires)

    def head(self, key: str) -> ObjectInfo | None:
        try:
            response = self._client.head_object(Bucket=self._bucket, Key=checked_key(key))
        except ClientError as error:
            if _code(error) in _NOT_FOUND_CODES:
                return None
            raise StorageError("head failed") from error
        except BotoCoreError as error:
            raise StorageError("head failed") from error
        return ObjectInfo(
            size=int(response["ContentLength"]),
            content_type=response.get("ContentType"),
            etag=response.get("ETag"),
        )

    def copy(self, source_key: str, final_key: str, if_match: str) -> None:
        """The precondition asks the provider to refuse a replaced source; the copy result's
        ETag is checked as well, so a provider that ignores the precondition still cannot
        leave an unchecked version under the final key."""
        try:
            response = self._client.copy_object(
                Bucket=self._bucket,
                Key=checked_final_key(final_key),
                CopySource={"Bucket": self._bucket, "Key": checked_staging_key(source_key)},
                CopySourceIfMatch=if_match,
                MetadataDirective="COPY",
            )
        except ClientError as error:
            if _code(error) in _CHANGED_CODES:
                raise ObjectChangedError("the source changed since it was checked") from error
            if _code(error) in _NOT_FOUND_CODES:
                raise ObjectNotFoundError("no such object") from error
            raise StorageError("copy failed") from error
        except BotoCoreError as error:
            raise StorageError("copy failed") from error
        if response.get("CopyObjectResult", {}).get("ETag") != if_match:
            changed = ObjectChangedError("the source changed since it was checked")
            try:
                self.delete(final_key)
            except StorageError as error:  # the tamper signal must survive a failed cleanup
                raise changed from error
            raise changed

    def delete(self, key: str) -> None:
        try:
            self._client.delete_object(Bucket=self._bucket, Key=checked_key(key))
        except ClientError as error:
            # S3 answers 204 for a key that is not there. A bare 404 or `NoSuchBucket` means a
            # wrong endpoint or bucket: the object may well remain, so it is not "deleted".
            if _code(error) != "NoSuchKey":
                raise StorageError("delete failed") from error
        except BotoCoreError as error:
            raise StorageError("delete failed") from error

    def stream(self, key: str, chunk_size: int = STREAM_CHUNK_BYTES) -> Generator[bytes]:
        checked_final_key(key)  # scans and reads never touch a staging object
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
        except ClientError as error:
            if _code(error) in _NOT_FOUND_CODES:
                raise ObjectNotFoundError("no such object") from error
            raise StorageError("get failed") from error
        except BotoCoreError as error:
            raise StorageError("get failed") from error
        body = response["Body"]
        try:
            yield from body.iter_chunks(chunk_size)
        except (BotoCoreError, OSError) as error:
            raise StorageError("read failed") from error
        finally:
            body.close()

    def delete_prefix(self, prefix: str) -> int:
        checked_prefix(prefix)
        deleted = 0
        try:
            pages = self._client.get_paginator("list_objects_v2").paginate(
                Bucket=self._bucket, Prefix=prefix, PaginationConfig={"PageSize": DELETE_BATCH}
            )
            for page in pages:
                keys = [{"Key": item["Key"]} for item in page.get("Contents", [])]
                if keys:
                    deleted += self._delete_batch(keys)
        except (BotoCoreError, ClientError) as error:
            raise StorageError("delete by prefix failed") from error
        return deleted

    def delete_stale_staging(self, before: datetime) -> int:
        deleted = 0
        try:
            pages = self._client.get_paginator("list_objects_v2").paginate(
                Bucket=self._bucket,
                Prefix=FIRMS_PREFIX,
                PaginationConfig={
                    "PageSize": DELETE_BATCH,
                    "MaxItems": DELETE_BATCH * MAX_SWEEP_PAGES,
                },
            )
            for page in pages:
                keys = [
                    {"Key": item["Key"]}
                    for item in page.get("Contents", [])
                    if is_staging_key(item["Key"]) and item["LastModified"] < before
                ]
                if keys:
                    deleted += self._delete_batch(keys)
        except (BotoCoreError, ClientError) as error:
            raise StorageError("staging sweep failed") from error
        return deleted

    def _delete_batch(self, keys: list[dict[str, str]]) -> int:
        response = self._client.delete_objects(
            Bucket=self._bucket, Delete={"Objects": keys, "Quiet": True}
        )
        if response.get("Errors"):
            raise StorageError("some objects could not be deleted")
        return len(keys)
