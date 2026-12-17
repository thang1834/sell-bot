import time
from datetime import UTC, datetime

import pytest

from sell_bot.payments.adapter import (
    PaymentCheckRequest,
    PaymentStatus,
    sign_payload,
    verify_payload,
)
from sell_bot.payments.gas import GasPaymentAdapter, parse_gas_response
from sell_bot.payments.mock import MockBankTransfer, MockGasAdapter, MockGasEndpoint

SECRET = "shop-shared-secret"
REQUEST = PaymentCheckRequest(
    shop_code="shop-a",
    payment_code="NAPABC123",
    amount_vnd=160_000,
    created_after=datetime(2026, 12, 16, 11, 0, tzinfo=UTC),
)


def test_signature_verifies_and_tampering_fails():
    body = REQUEST.payload(SECRET, timestamp=1_000_000, nonce="nonce-1")
    assert verify_payload(body, SECRET, now=1_000_100)
    tampered = {**body, "amount": 1}
    assert not verify_payload(tampered, SECRET, now=1_000_100)
    assert not verify_payload(body, "wrong-secret", now=1_000_100)


def test_signature_rejects_stale_timestamp():
    body = REQUEST.payload(SECRET, timestamp=1_000_000, nonce="nonce-2")
    assert not verify_payload(body, SECRET, now=1_000_000 + 301)


def test_canonical_signing_is_deterministic():
    body = REQUEST.payload(SECRET, timestamp=42, nonce="n")
    assert body["signature"] == sign_payload(body, SECRET)


async def test_mock_gas_matched_not_found_and_error():
    endpoint = MockGasEndpoint(
        shared_secret=SECRET,
        transfers=[
            MockBankTransfer(
                bank_tx_id="tx-1",
                payment_code="NAPABC123",
                amount_vnd=160_000,
                transacted_at=datetime(2026, 12, 16, 11, 5, tzinfo=UTC),
            )
        ],
    )
    adapter = MockGasAdapter(endpoint)
    result = await adapter.check_payment(
        REQUEST, endpoint="https://gas.example/check", shared_secret=SECRET
    )
    assert result.status is PaymentStatus.MATCHED
    assert result.bank_tx_id == "tx-1" and result.amount_vnd == 160_000

    other = PaymentCheckRequest("shop-a", "NAPZZZ999", 50_000, REQUEST.created_after)
    result = await adapter.check_payment(
        other, endpoint="https://gas.example/check", shared_secret=SECRET
    )
    assert result.status is PaymentStatus.NOT_FOUND

    endpoint.force_error = True
    result = await adapter.check_payment(
        REQUEST, endpoint="https://gas.example/check", shared_secret=SECRET
    )
    assert result.status is PaymentStatus.ERROR
    assert result.error_code == "bank_unavailable"


async def test_mock_gas_underpayment_surfaces_as_matched():
    # Like the real GAS endpoint, matching is by payment code only: an
    # underpayment returns matched with its real amount so sell-bot can
    # route it to manual review instead of treating it as not_found.
    endpoint = MockGasEndpoint(
        shared_secret=SECRET,
        transfers=[MockBankTransfer("tx-short", "NAPABC123", 40_000)],
    )
    result = await MockGasAdapter(endpoint).check_payment(
        REQUEST, endpoint="https://gas.example/check", shared_secret=SECRET
    )
    assert result.status is PaymentStatus.MATCHED
    assert result.bank_tx_id == "tx-short" and result.amount_vnd == 40_000


def test_mock_gas_rejects_replay_and_bad_signature():
    endpoint = MockGasEndpoint(shared_secret=SECRET)
    body = REQUEST.payload(SECRET, timestamp=int(time.time()), nonce="same-nonce")
    assert endpoint.handle(body)["status"] == "not_found"
    replay = endpoint.handle(body)
    assert replay == {"status": "error", "error_code": "replayed_nonce"}
    forged = REQUEST.payload("attacker-secret", timestamp=int(time.time()), nonce="n2")
    assert endpoint.handle(forged)["error_code"] == "invalid_signature"


def test_parse_gas_response():
    result = parse_gas_response(
        {
            "status": "matched",
            "bank_tx_id": "tx-9",
            "amount": 200_000,
            "description": "NAPABC123",
            "transacted_at": "2026-12-16T11:05:00Z",
        }
    )
    assert result.status is PaymentStatus.MATCHED
    assert result.transacted_at == datetime(2026, 12, 16, 11, 5, tzinfo=UTC)


async def test_gas_adapter_requires_https():
    with pytest.raises(Exception, match="https"):
        await GasPaymentAdapter().check_payment(
            REQUEST, endpoint="http://gas.example/check", shared_secret=SECRET
        )
