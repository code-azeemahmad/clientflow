"""Object storage. `get_storage()` returns the adapter selected by `STORAGE_BACKEND`."""

from functools import cache

from app.core.config import get_settings
from app.integrations.storage.base import StorageClient
from app.integrations.storage.fake import FakeStorage
from app.integrations.storage.s3compat import S3CompatStorage


@cache
def get_storage() -> StorageClient:
    """One client per process (boto3 clients are thread-safe and reuse connections)."""
    settings = get_settings()
    if settings.storage_backend == "fake":
        return FakeStorage()
    endpoint, key_id = settings.s3_endpoint_url, settings.s3_access_key_id
    secret, bucket = settings.s3_secret_access_key, settings.s3_bucket
    if endpoint is None or key_id is None or secret is None or bucket is None:
        # Settings validation refuses this at startup; never fall back to the fake.
        raise RuntimeError("STORAGE_BACKEND=s3compat needs the four S3_* variables")
    return S3CompatStorage.from_settings(str(endpoint), key_id, secret.get_secret_value(), bucket)
