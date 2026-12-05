"""Create the object-storage buckets (idempotent). Run once per environment, e.g. by compose.

- Evidence bucket: ciphertext blobs only.
- ID-image bucket: isolated, with a lifecycle rule expiring objects (ARCHITECTURE section 11).
  S3 lifecycle has day granularity, so ID_IMAGE_TTL_HOURS is rounded up to whole days; the
  retention sweep (S19) enforces the exact hour TTL.
"""

from __future__ import annotations

import math
import sys
import time

from botocore.exceptions import BotoCoreError, ClientError

from app.core.resources import make_s3_client
from app.core.settings import get_settings


def main() -> int:
    settings = get_settings()
    s3 = make_s3_client(settings)

    for attempt in range(30):
        try:
            s3.list_buckets()
            break
        except (BotoCoreError, ClientError):
            if attempt == 29:
                print("storage not reachable", file=sys.stderr)
                return 1
            time.sleep(1)

    existing = {b["Name"] for b in s3.list_buckets().get("Buckets", [])}
    for bucket in (settings.s3_bucket, settings.s3_id_bucket):
        if bucket not in existing:
            s3.create_bucket(Bucket=bucket)
            print(f"created bucket {bucket}")

    days = max(1, math.ceil(settings.id_image_ttl_hours / 24))
    s3.put_bucket_lifecycle_configuration(
        Bucket=settings.s3_id_bucket,
        LifecycleConfiguration={
            "Rules": [
                {
                    "ID": "id-image-ttl",
                    "Status": "Enabled",
                    "Filter": {"Prefix": ""},
                    "Expiration": {"Days": days},
                }
            ]
        },
    )
    print(f"storage ready (id-image expiry {days}d)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
