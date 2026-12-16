#!/usr/bin/env python3
"""Send one signed test request to a shop GAS reconciler endpoint.

Usage (values stay in your shell, never commit them):
    GAS_ENDPOINT=https://script.google.com/macros/s/.../exec \
    SHARED_SECRET=... SHOP_CODE=trial-shop \
    python3 gas-reconciler/test-request.py

A healthy endpoint answers {"status": "not_found"} for the fake payment
code below, or {"status": "error", "error_code": "..."} with a clear code
(for example vcb_captcha_required). Anything else means the deployment,
Script Properties or signature setup needs fixing before onboarding.
"""

import hashlib
import hmac
import json
import os
import secrets
import sys
import time
import urllib.request
from datetime import UTC, datetime


def main() -> int:
    endpoint = os.environ.get("GAS_ENDPOINT", "")
    secret = os.environ.get("SHARED_SECRET", "")
    shop_code = os.environ.get("SHOP_CODE", "")
    if not endpoint.startswith("https://") or not secret or not shop_code:
        print("Set GAS_ENDPOINT (https), SHARED_SECRET and SHOP_CODE first.")
        return 2
    body = {
        "shop_code": shop_code,
        "payment_code": "NAPSMOKETEST",
        "amount": 1000,
        "created_after": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "timestamp": int(time.time()),
        "nonce": secrets.token_hex(16),
    }
    canonical = "|".join(
        str(body[field])
        for field in (
            "shop_code",
            "payment_code",
            "amount",
            "created_after",
            "timestamp",
            "nonce",
        )
    )
    body["signature"] = hmac.new(
        secret.encode(), canonical.encode(), hashlib.sha256
    ).hexdigest()
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        print(response.read().decode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
