"""In-memory mock of a shop GAS endpoint for tests and local development.

It verifies the HMAC signature, timestamp window and nonce replay exactly
like the real endpoint must, then matches registered bank transfers.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime

from sell_bot.payments.adapter import (
    PaymentCheckRequest,
    PaymentCheckResult,
    verify_payload,
)
from sell_bot.payments.gas import parse_gas_response


@dataclass
class MockBankTransfer:
    bank_tx_id: str
    payment_code: str
    amount_vnd: int
    description: str = ""
    transacted_at: datetime | None = None


@dataclass
class MockGasEndpoint:
    shared_secret: str
    transfers: list[MockBankTransfer] = field(default_factory=list)
    force_error: bool = False
    _used_nonces: set[str] = field(default_factory=set)

    def handle(self, body: dict, *, now: int | None = None) -> dict:
        if not verify_payload(body, self.shared_secret, now=now):
            return {"status": "error", "error_code": "invalid_signature"}
        nonce = str(body.get("nonce", ""))
        if nonce in self._used_nonces:
            return {"status": "error", "error_code": "replayed_nonce"}
        self._used_nonces.add(nonce)
        if self.force_error:
            return {"status": "error", "error_code": "bank_unavailable"}
        for transfer in self.transfers:
            # Match by payment code only, like the real GAS endpoint: an
            # underpayment must surface as matched with its real amount so
            # sell-bot can route it to manual review instead of not_found.
            if transfer.payment_code == body["payment_code"]:
                return {
                    "status": "matched",
                    "bank_tx_id": transfer.bank_tx_id,
                    "amount": transfer.amount_vnd,
                    "description": transfer.description or transfer.payment_code,
                    "transacted_at": (
                        transfer.transacted_at.isoformat().replace("+00:00", "Z")
                        if transfer.transacted_at
                        else None
                    ),
                }
        return {"status": "not_found"}


class MockGasAdapter:
    """PaymentAdapter backed by MockGasEndpoint; never touches a real bank."""

    def __init__(self, endpoint: MockGasEndpoint) -> None:
        self._endpoint = endpoint

    async def check_payment(
        self, request: PaymentCheckRequest, *, endpoint: str, shared_secret: str
    ) -> PaymentCheckResult:
        body = request.payload(shared_secret, timestamp=int(time.time()))
        return parse_gas_response(self._endpoint.handle(body))
