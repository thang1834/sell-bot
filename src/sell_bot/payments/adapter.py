"""Payment reconciliation interface and HMAC signing contract.

Implements the GAS endpoint contract in
docs/03-backend-data/payment-vcb-hybrid.md. The signature covers the
canonical string ``shop_code|payment_code|amount|created_after|timestamp|nonce``.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

MAX_TIMESTAMP_SKEW_SECONDS = 300


class PaymentStatus(StrEnum):
    MATCHED = "matched"
    NOT_FOUND = "not_found"
    ERROR = "error"


@dataclass(frozen=True)
class PaymentCheckRequest:
    shop_code: str
    payment_code: str
    amount_vnd: int
    created_after: datetime

    def payload(
        self, shared_secret: str, timestamp: int | None = None, nonce: str | None = None
    ) -> dict:
        timestamp = int(time.time()) if timestamp is None else timestamp
        nonce = secrets.token_hex(16) if nonce is None else nonce
        body = {
            "shop_code": self.shop_code,
            "payment_code": self.payment_code,
            "amount": self.amount_vnd,
            "created_after": self.created_after.isoformat().replace("+00:00", "Z"),
            "timestamp": timestamp,
            "nonce": nonce,
        }
        body["signature"] = sign_payload(body, shared_secret)
        return body


@dataclass(frozen=True)
class PaymentCheckResult:
    status: PaymentStatus
    bank_tx_id: str | None = None
    amount_vnd: int | None = None
    description: str = ""
    transacted_at: datetime | None = None
    error_code: str = ""


class PaymentGatewayError(RuntimeError):
    """Transport or protocol failure talking to the reconciliation endpoint."""


class PaymentAdapter(Protocol):
    async def check_payment(
        self, request: PaymentCheckRequest, *, endpoint: str, shared_secret: str
    ) -> PaymentCheckResult:
        """Ask the shop reconciliation service whether a transfer arrived."""
        ...


def canonical_string(body: dict) -> str:
    return "|".join(
        [
            str(body["shop_code"]),
            str(body["payment_code"]),
            str(body["amount"]),
            str(body["created_after"]),
            str(body["timestamp"]),
            str(body["nonce"]),
        ]
    )


def sign_payload(body: dict, shared_secret: str) -> str:
    return hmac.new(
        shared_secret.encode("utf-8"),
        canonical_string(body).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_payload(
    body: dict,
    shared_secret: str,
    *,
    now: int | None = None,
    max_skew_seconds: int = MAX_TIMESTAMP_SKEW_SECONDS,
) -> bool:
    """Check signature and timestamp freshness (nonce replay is stateful)."""
    signature = str(body.get("signature", ""))
    if not signature:
        return False
    expected = sign_payload(body, shared_secret)
    if not hmac.compare_digest(signature, expected):
        return False
    timestamp = int(body.get("timestamp", 0))
    current = int(time.time()) if now is None else now
    return abs(current - timestamp) <= max_skew_seconds
