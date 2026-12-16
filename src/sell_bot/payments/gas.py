"""HTTP client for a shop's GAS reconciliation endpoint."""

from __future__ import annotations

from datetime import datetime

import aiohttp

from sell_bot.payments.adapter import (
    PaymentCheckRequest,
    PaymentCheckResult,
    PaymentGatewayError,
    PaymentStatus,
)


class GasPaymentAdapter:
    def __init__(self, timeout_seconds: float = 30.0) -> None:
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)

    async def check_payment(
        self, request: PaymentCheckRequest, *, endpoint: str, shared_secret: str
    ) -> PaymentCheckResult:
        if not endpoint.startswith("https://"):
            raise PaymentGatewayError("GAS endpoint must use https")
        payload = request.payload(shared_secret)
        try:
            async with aiohttp.ClientSession(timeout=self._timeout) as session:
                async with session.post(endpoint, json=payload) as response:
                    if response.status != 200:
                        raise PaymentGatewayError(f"GAS endpoint returned HTTP {response.status}")
                    data = await response.json(content_type=None)
        except aiohttp.ClientError as exc:
            raise PaymentGatewayError("cannot reach GAS endpoint") from exc
        return parse_gas_response(data)


def parse_gas_response(data: dict) -> PaymentCheckResult:
    status_raw = str(data.get("status", "error"))
    try:
        status = PaymentStatus(status_raw)
    except ValueError as exc:
        raise PaymentGatewayError(f"unknown GAS status: {status_raw}") from exc
    transacted_at = None
    if data.get("transacted_at"):
        transacted_at = datetime.fromisoformat(str(data["transacted_at"]).replace("Z", "+00:00"))
    return PaymentCheckResult(
        status=status,
        bank_tx_id=data.get("bank_tx_id"),
        amount_vnd=data.get("amount"),
        description=str(data.get("description", "")),
        transacted_at=transacted_at,
        error_code=str(data.get("error_code", "")),
    )
