"""S3 stand-in for the local stack (compose.dev.yml `storage`): moto's server mode.

The API, the worker and the browser share it, which the in-memory `FakeStorage` cannot do
(D-38, D-39). Local only: it checks no signatures and forgets everything on restart.
"""

import os
import signal
import threading

import boto3
from moto.server import ThreadedMotoServer

PORT = int(os.environ["STORAGE_PORT"])
BUCKET = os.environ["S3_BUCKET"]
WEB_ORIGIN = os.environ["WEB_ORIGIN"]


def create_bucket() -> None:
    client = boto3.client(
        "s3",
        endpoint_url=f"http://localhost:{PORT}",
        region_name="us-east-1",
        aws_access_key_id="local",
        aws_secret_access_key="local",  # noqa: S106 - checks no credentials
    )
    client.create_bucket(Bucket=BUCKET)
    # The same rule as the real bucket (infra/r2/cors.json), for the local web origin.
    client.put_bucket_cors(
        Bucket=BUCKET,
        CORSConfiguration={
            "CORSRules": [
                {
                    "AllowedOrigins": [WEB_ORIGIN],
                    "AllowedMethods": ["PUT"],
                    "AllowedHeaders": ["Content-Type"],
                    "MaxAgeSeconds": 3600,
                }
            ]
        },
    )


def main() -> None:
    stop = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())
    server = ThreadedMotoServer(ip_address="0.0.0.0", port=PORT, verbose=False)  # noqa: S104
    server.start()
    create_bucket()
    stop.wait()
    server.stop()


if __name__ == "__main__":
    main()
