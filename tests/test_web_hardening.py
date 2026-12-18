"""Web hardening: bounded rate limiting and malformed-input handling."""

import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

from aiohttp.test_utils import TestClient, TestServer

from sell_bot.services.public_api import PublicApiService
from sell_bot.web.miniapp import verify_init_data
from sell_bot.web.rate_limit import FixedWindowRateLimiter
from tests.test_partner_api import CIPHER, _setup


def test_rate_limiter_is_bounded_and_prunes_expired_buckets():
    now = [1_800_000_000.0]
    limiter = FixedWindowRateLimiter(2, max_buckets=3, clock=lambda: now[0])

    assert limiter.allow("key-a")
    assert limiter.allow("key-b")
    assert limiter.allow("key-c")
    # A flood of unique invalid keys cannot create more buckets this minute,
    # while an already tracked key keeps its normal allowance.
    assert not limiter.allow("key-d")
    assert limiter.allow("key-a")
    assert not limiter.allow("key-a")
    assert len(limiter) == 3
    # Raw credential fragments are not retained as bucket keys.
    assert all("key-" not in bucket for bucket in limiter._windows)

    now[0] += 61
    assert limiter.allow("key-d")
    assert len(limiter) == 1


def _sign_init_data(pairs: dict[str, str], bot_token: str) -> str:
    data_check = "\n".join(f"{key}={pairs[key]}" for key in sorted(pairs))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    signed = dict(pairs)
    signed["hash"] = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    return urlencode(signed)


def test_verify_init_data_rejects_malformed_or_future_payloads():
    token = "123:test-token"
    now = int(time.time())
    valid_user = json.dumps({"id": 250})

    malformed_date = _sign_init_data({"auth_date": "not-a-date", "user": valid_user}, token)
    assert verify_init_data(malformed_date, token, now=now) is None

    future = _sign_init_data({"auth_date": str(now + 3600), "user": valid_user}, token)
    assert verify_init_data(future, token, now=now) is None

    string_id = _sign_init_data(
        {"auth_date": str(now), "user": json.dumps({"id": "250"})}, token
    )
    assert verify_init_data(string_id, token, now=now) is None


async def test_malformed_web_inputs_return_4xx_not_500(session_factory):
    (shop_id, variant_id, _partner_id, owner), raw_key, app = await _setup(session_factory)
    async with session_factory() as session:
        _key, public_key = await PublicApiService(session, shop_id, CIPHER).create_api_key(
            owner, "hardening"
        )
        await session.commit()

    async with TestClient(TestServer(app)) as client:
        partner_headers = {"X-API-Key": raw_key, "Idempotency-Key": "hardening-1"}
        body_not_object = await client.post(
            "/api/partner/orders", headers=partner_headers, json=[variant_id, 1]
        )
        assert body_not_object.status == 422
        assert (await body_not_object.json())["error"] == "invalid_body"

        long_key = await client.post(
            "/api/partner/orders",
            headers={"X-API-Key": raw_key, "Idempotency-Key": "x" * 151},
            json={"productId": variant_id, "qty": 1},
        )
        assert long_key.status == 422
        assert (await long_key.json())["error"] == "invalid_idempotency_key"

        huge_id = await client.post(
            "/api/partner/orders",
            headers={**partner_headers, "Idempotency-Key": "hardening-2"},
            json={"productId": 2**63, "qty": 1},
        )
        assert huge_id.status == 422
        assert (await huge_id.json())["error"] == "invalid_product_id"

        bool_qty = await client.post(
            "/api/partner/orders",
            headers={**partner_headers, "Idempotency-Key": "hardening-3"},
            json={"productId": variant_id, "qty": True},
        )
        assert bool_qty.status == 422
        assert (await bool_qty.json())["error"] == "invalid_qty"

        bad_shop = await client.get("/api/miniapp/catalog?shop_id=abc")
        assert bad_shop.status == 400

        mini_body_not_object = await client.post("/api/miniapp/orders", json=[shop_id])
        assert mini_body_not_object.status == 400

        mini_invalid_json = await client.post(
            "/api/miniapp/orders",
            data="{",
            headers={"Content-Type": "application/json"},
        )
        assert mini_invalid_json.status == 400

        mini_bool_qty = await client.post(
            "/api/miniapp/orders",
            json={"shop_id": shop_id, "variant_id": variant_id, "qty": True},
        )
        assert mini_bool_qty.status == 400

        bad_limit = await client.get(
            "/api/v1/orders?limit=abc",
            headers={"Authorization": f"Bearer {public_key}"},
        )
        assert bad_limit.status == 400
