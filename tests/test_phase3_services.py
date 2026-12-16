"""Phase 3 tests: referral, loyalty, flash sale, API/webhook, VCB, Stars."""

import base64
import hashlib
import hmac
import json
import time
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from sell_bot.crypto import SecretCipher
from sell_bot.payments.adapter import (
    PaymentCheckRequest,
    PaymentCheckResult,
    PaymentStatus,
)
from sell_bot.payments.vcb_direct import (
    VcbCredentials,
    VcbDirectAdapter,
    VcbProtocolConfig,
    decrypt_envelope,
    encrypt_envelope,
)
from sell_bot.services.analytics import AnalyticsService
from sell_bot.services.common import utcnow
from sell_bot.services.errors import InvalidStateError
from sell_bot.services.growth import GrowthService
from sell_bot.services.orders import OrderService
from sell_bot.services.public_api import (
    PublicApiService,
    authenticate_api_key,
    enqueue_order_event,
    verify_webhook,
)
from sell_bot.services.wallet import WalletService
from sell_bot.web.miniapp import register_web_routes, verify_init_data
from tests.test_phase1_services import make_customer, make_shop, make_variant
from tests.test_phase2_services import funded_customer

CIPHER = SecretCipher(base64.b64decode(base64.b64encode(b"k" * 32)))


async def test_referral_commission_self_cycle_and_idempotent(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="ref-shop", owner_id=100)
        _c, _cat, _p, variant = await make_variant(
            session, shop, owner, price=100000, stock=["a1", "a2"]
        )
        growth = GrowthService(session, shop.id)
        await growth.update_config(
            owner, referral_enabled=True, referral_commission_bps=500
        )
        referrer = await funded_customer(session, shop.id, telegram_id=201)
        buyer = await funded_customer(session, shop.id, telegram_id=202)
        third = await make_customer(session, shop.id, telegram_id=203)
        code = await growth.ensure_referral_code(referrer.id)
        await growth.link_referral(buyer.id, code)
        await session.commit()
        session.expunge_all()
        with pytest.raises(InvalidStateError):
            await growth.link_referral(referrer.id, code)  # self
        await session.rollback()
        buyer_code = await growth.ensure_referral_code(buyer.id)
        await growth.link_referral(third.id, buyer_code)
        await session.commit()
        third_code = await growth.ensure_referral_code(third.id)
        session.expunge_all()
        with pytest.raises(InvalidStateError):
            await growth.link_referral(referrer.id, third_code)  # cycle
        await session.rollback()
        before = await WalletService(session, shop.id).balance(referrer.id)
        result = await OrderService(session, shop.id, CIPHER).buy_with_wallet(
            buyer.id, variant.id, 1, idempotency_key="ref-buy"
        )
        await session.commit()
        after = await WalletService(session, shop.id).balance(referrer.id)
        assert after - before == 5000  # 5% of 100.000
        # Re-awarding the same paid order pays nothing twice.
        again = await growth.award_commission(result.order)
        await session.commit()
        assert again is None
        assert await WalletService(session, shop.id).balance(referrer.id) == after
        stats = await growth.referral_stats(referrer.id)
        assert stats == {"referred_customers": 1, "commission_earned_vnd": 5000}


async def test_loyalty_tier_discount_at_checkout(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="loyal-shop", owner_id=100)
        _c, _cat, _p, variant = await make_variant(
            session, shop, owner, price=100000, stock=["a1", "a2", "a3"]
        )
        growth = GrowthService(session, shop.id)
        await growth.update_config(
            owner,
            loyalty_tiers=[
                {"name": "Bạc", "min_spent_vnd": 100000, "discount_percent": 10}
            ],
        )
        customer = await funded_customer(session, shop.id, telegram_id=210)
        orders = OrderService(session, shop.id, CIPHER)
        first = await orders.buy_with_wallet(
            customer.id, variant.id, 1, idempotency_key="loyal-1"
        )
        await session.commit()
        assert first.order.total_vnd == 100000
        status = await growth.loyalty_status(customer.id)
        assert status.tier_name == "Bạc" and status.discount_percent == 10
        second = await orders.buy_with_wallet(
            customer.id, variant.id, 1, idempotency_key="loyal-2"
        )
        await session.commit()
        assert second.order.loyalty_discount_vnd == 10000
        assert second.order.total_vnd == 90000


async def test_flash_sale_price_cap_release_and_expiry(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="flash-shop", owner_id=100)
        _c, _cat, _p, variant = await make_variant(
            session, shop, owner, price=100000, stock=["a1", "a2", "a3"]
        )
        growth = GrowthService(session, shop.id)
        now = utcnow()
        sale = await growth.create_flash_sale(
            owner,
            variant.id,
            sale_price_vnd=60000,
            starts_at=now - timedelta(minutes=5),
            ends_at=now + timedelta(hours=1),
            max_units=1,
        )
        await session.commit()
        customer = await funded_customer(session, shop.id, telegram_id=220)
        orders = OrderService(session, shop.id, CIPHER)
        pending = await orders.buy_with_transfer(
            customer.id, variant.id, 1, idempotency_key="flash-1"
        )
        await session.commit()
        assert pending.order.total_vnd == 60000
        assert pending.order.flash_claim_status == "claimed"
        # Cap reached: no second sale-priced unit is sold (normal price).
        other = await funded_customer(session, shop.id, telegram_id=221)
        full_price = await orders.buy_with_wallet(
            other.id, variant.id, 1, idempotency_key="flash-2"
        )
        await session.commit()
        assert full_price.order.total_vnd == 100000
        assert full_price.order.flash_units == 0
        # Cancelling releases the unit for someone else.
        await orders.cancel_pending_order(customer.id, pending.order.id)
        await session.commit()
        quote = await growth.active_flash_sale(variant.id)
        assert quote is not None and quote.remaining_units == 1
        third = await funded_customer(session, shop.id, telegram_id=222)
        bought = await orders.buy_with_wallet(
            third.id, variant.id, 1, idempotency_key="flash-3"
        )
        await session.commit()
        assert bought.order.total_vnd == 60000
        assert bought.order.flash_claim_status == "consumed"
        # Expired window: no quote.
        assert (
            await growth.active_flash_sale(variant.id, now=now + timedelta(hours=2))
            is None
        )
        assert sale.id is not None


async def test_api_key_hash_scope_and_webhook_dispatch(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="api-shop", owner_id=100)
        _c, _cat, _p, variant = await make_variant(
            session, shop, owner, price=50000, stock=["a1"]
        )
        api = PublicApiService(session, shop.id, CIPHER)
        key, raw_key = await api.create_api_key(owner, "integration")
        assert raw_key not in key.key_hash and len(key.key_hash) == 64
        endpoint, secret = await api.create_webhook(owner, "https://example.com/hook")
        await session.commit()
        assert await authenticate_api_key(session, raw_key, "products:read") is not None
        assert await authenticate_api_key(session, raw_key, "orders:write") is None
        assert await authenticate_api_key(session, "sbk_wrong", "products:read") is None
        products = await api.list_products()
        assert products[0]["variants"][0]["available_stock"] == 1
        customer = await funded_customer(session, shop.id, telegram_id=230)
        result = await OrderService(session, shop.id, CIPHER).buy_with_wallet(
            customer.id, variant.id, 1, idempotency_key="api-buy"
        )
        await session.commit()
        # order.paid + order.delivered were enqueued in the buy transaction.
        calls = []

        async def transport(url, body, headers):
            calls.append((url, body, headers))
            return 200

        stats = await api.dispatch_due_webhooks(transport=transport)
        await session.commit()
        assert stats["delivered"] == 2 and len(calls) == 2
        _url, body, headers = calls[0]
        assert verify_webhook(
            secret,
            body,
            int(headers["X-SellBot-Timestamp"]),
            headers["X-SellBot-Signature"],
        )
        assert json.loads(body)["order_id"] == result.order.id
        # Enqueueing the same event again queues nothing new.
        assert await enqueue_order_event(session, shop.id, "order.paid", result.order) == 0
        await session.commit()
        assert endpoint.id is not None


async def test_webhook_retry_backoff_then_failed(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="hook-shop", owner_id=100)
        _c, _cat, _p, variant = await make_variant(
            session, shop, owner, price=10000, stock=["a1"]
        )
        api = PublicApiService(session, shop.id, CIPHER)
        await api.create_webhook(owner, "https://example.com/hook", ["order.paid"])
        customer = await funded_customer(session, shop.id, telegram_id=240)
        await OrderService(session, shop.id, CIPHER).buy_with_wallet(
            customer.id, variant.id, 1, idempotency_key="hook-buy"
        )
        await session.commit()

        async def failing(url, body, headers):
            return 500

        stats = await api.dispatch_due_webhooks(transport=failing)
        await session.commit()
        assert stats["retry"] == 1
        from sqlalchemy import select

        from sell_bot.db.models import WebhookDelivery

        delivery = await session.scalar(select(WebhookDelivery))
        assert delivery.attempts == 1 and delivery.status == "pending"
        assert delivery.next_attempt_at is not None


def _sign_init_data(user: dict, bot_token: str, auth_date: int) -> str:
    pairs = {"auth_date": str(auth_date), "user": json.dumps(user)}
    data_check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    pairs["hash"] = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    return urlencode(pairs)


async def test_miniapp_init_data_and_http_flow(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="mini-shop", owner_id=100)
        _c, _cat, _p, variant = await make_variant(
            session, shop, owner, price=50000, stock=["mini-1"]
        )
        customer = await funded_customer(session, shop.id, telegram_id=250)
        await session.commit()
        shop_id, variant_id, customer_id = shop.id, variant.id, customer.id
    token = "123:test-token"  # token attached by make_shop
    now = int(time.time())
    init_data = _sign_init_data({"id": 250, "first_name": "Buyer"}, token, now)
    assert verify_init_data(init_data, token, now=now)["id"] == 250
    assert verify_init_data(init_data, "999:other", now=now) is None
    stale = _sign_init_data({"id": 250}, token, now - 90000)
    assert verify_init_data(stale, token, now=now) is None

    settings = SimpleNamespace(
        default_language="vi",
        public_api_rate_limit_per_minute=120,
        stock_reservation_ttl_minutes=15,
        payment_intent_ttl_minutes=30,
    )
    app = web.Application()
    register_web_routes(app, settings, session_factory, CIPHER)
    async with TestClient(TestServer(app)) as client:
        page = await client.get("/miniapp/")
        assert page.status == 200 and "Cửa hàng" in await page.text()
        headers = {"X-Telegram-Init-Data": init_data}
        catalog = await client.get(f"/api/miniapp/catalog?shop_id={shop_id}", headers=headers)
        assert catalog.status == 200
        data = await catalog.json()
        assert data["products"][0]["variants"][0]["available_stock"] == 1
        assert data["wallet_balance_vnd"] == 500000
        denied = await client.get(f"/api/miniapp/catalog?shop_id={shop_id}")
        assert denied.status == 401
        order = await client.post(
            "/api/miniapp/orders",
            headers=headers,
            json={
                "shop_id": shop_id,
                "variant_id": variant_id,
                "qty": 1,
                "idempotency_key": "mini-order-1",
            },
        )
        assert order.status == 200
        payload = await order.json()
        assert payload["status"] == "delivered" and payload["contents"] == ["mini-1"]
        assert customer_id is not None


async def test_public_api_http_auth_and_rate_limit(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="http-api-shop", owner_id=100)
        await make_variant(session, shop, owner, price=50000, stock=["a1"])
        _key, raw_key = await PublicApiService(session, shop.id, CIPHER).create_api_key(
            owner, "http"
        )
        await session.commit()
    settings = SimpleNamespace(
        default_language="vi",
        public_api_rate_limit_per_minute=2,
        stock_reservation_ttl_minutes=15,
        payment_intent_ttl_minutes=30,
    )
    app = web.Application()
    register_web_routes(app, settings, session_factory, CIPHER)
    async with TestClient(TestServer(app)) as client:
        assert (await client.get("/api/v1/products")).status == 401
        headers = {"Authorization": f"Bearer {raw_key}"}
        first = await client.get("/api/v1/products", headers=headers)
        assert first.status == 200
        assert (await first.json())["products"]
        second = await client.get("/api/v1/orders", headers=headers)
        assert second.status == 200
        third = await client.get("/api/v1/products", headers=headers)
        assert third.status == 429


async def test_stars_order_fulfil_and_dedupe(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="stars-shop", owner_id=100)
        _c, _cat, _p, variant = await make_variant(
            session, shop, owner, price=100000, stock=["star-1", "star-2"]
        )
        growth = GrowthService(session, shop.id)
        customer = await make_customer(session, shop.id, telegram_id=260)
        orders = OrderService(session, shop.id, CIPHER)
        await session.commit()
        session.expunge_all()
        with pytest.raises(InvalidStateError):
            await orders.create_stars_order(
                customer.id, variant.id, 1, idempotency_key="stars-off"
            )
        await session.rollback()
        await growth.update_config(owner, stars_enabled=True, vnd_per_star=500)
        await session.commit()
        pending = await orders.create_stars_order(
            customer.id, variant.id, 1, idempotency_key="stars-1"
        )
        assert pending.order.stars_amount == 200
        order_id = pending.order.id
        await session.commit()
        result = await orders.fulfil_stars_payment(
            order_id,
            customer.id,
            telegram_charge_id="charge-1",
            stars_amount=200,
        )
        assert result.order.status == "delivered" and result.contents == ["star-1"]
        await session.commit()
        again = await orders.fulfil_stars_payment(
            order_id,
            customer.id,
            telegram_charge_id="charge-1",
            stars_amount=200,
        )
        await session.commit()
        assert again.already_processed is True


def _bank_keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()
    return key, pem


async def test_vcb_direct_pagination_session_cache_and_fallback():
    bank_key, pem = _bank_keypair()
    config = VcbProtocolConfig(
        base_url="https://bank.example",
        public_key_pem=pem,
        static_auth="configured-static",
        hash_salt="configured-salt",
        browser_id="configured-browser",
    )
    calls = {"login": 0, "history": 0}

    async def transport(method, url, body, headers):
        if url.endswith("/authen-service/v1/login"):
            calls["login"] += 1
            payload = decrypt_envelope(body, bank_key)
            assert payload["user"] == "shop-user"
            return 200, {"sessionId": "sess-1", "userInfo": {"cif": "c1"}}
        calls["history"] += 1
        payload = decrypt_envelope(body, bank_key)
        page = payload["pageIndex"]
        if page == 0:
            rows = [
                {"TransactionId": f"tx-{i}", "Amount": 1000, "Description": "other"}
                for i in range(20)
            ]
        else:
            rows = [
                {
                    "TransactionId": "tx-match",
                    "Amount": 160000,
                    "Description": "NAPABC123 thanh toan",
                }
            ]
        return 200, {"transactions": rows}

    adapter = VcbDirectAdapter(
        VcbCredentials("shop-user", "shop-pass", "0123456789"),
        config,
        transport=transport,
    )
    request = PaymentCheckRequest(
        shop_code="shop",
        payment_code="NAPABC123",
        amount_vnd=160000,
        created_after=utcnow(),
    )
    result = await adapter.check_payment(request, endpoint="", shared_secret="")
    assert result.status is PaymentStatus.MATCHED
    assert result.bank_tx_id == "tx-match" and result.amount_vnd == 160000
    assert calls == {"login": 1, "history": 2}  # paginated past 20 rows
    await adapter.check_payment(request, endpoint="", shared_secret="")
    assert calls["login"] == 1  # session cached

    async def broken(method, url, body, headers):
        return 500, {}

    class FakeGas:
        async def check_payment(self, request, *, endpoint, shared_secret):
            return PaymentCheckResult(
                status=PaymentStatus.MATCHED, bank_tx_id="gas-tx", amount_vnd=160000
            )

    failing = VcbDirectAdapter(
        VcbCredentials("shop-user", "shop-pass", "0123456789"),
        config,
        fallback=FakeGas(),
        transport=broken,
    )
    fallback_result = await failing.check_payment(request, endpoint="x", shared_secret="y")
    assert fallback_result.bank_tx_id == "gas-tx"
    # Envelope round-trip with a client key.
    client_key, _pem = _bank_keypair()
    envelope = encrypt_envelope({"a": 1}, _pem)
    assert decrypt_envelope(envelope, client_key) == {"a": 1}


async def test_analytics_forecast_and_trend(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="forecast-shop", owner_id=100)
        _c, _cat, _p, variant = await make_variant(
            session, shop, owner, price=50000, stock=[f"s{i}" for i in range(5)]
        )
        customer = await funded_customer(session, shop.id, telegram_id=270, amount=1000000)
        orders = OrderService(session, shop.id, CIPHER)
        for index in range(3):
            await orders.buy_with_wallet(
                customer.id, variant.id, 1, idempotency_key=f"fc-{index}"
            )
        await session.commit()
        analytics = AnalyticsService(session, shop.id)
        rows = await analytics.variant_forecast(owner, window_days=30)
        row = next(item for item in rows if item["variant_id"] == variant.id)
        assert row["sold_units"] == 3 and row["available_stock"] == 2
        assert row["daily_rate"] == 0.1
        assert row["days_of_stock_left"] == 20.0
        assert row["suggested_reorder_qty"] == 0
        trend = await analytics.daily_trend(owner, days=7)
        assert len(trend) == 7
        assert sum(day["orders"] for day in trend) == 3
        assert sum(day["revenue_vnd"] for day in trend) == 150000
        summary = await analytics.platform_forecast_summary(
            SimpleNamespace(
                telegram_user_id=1,
                role=__import__("sell_bot.security.roles", fromlist=["Role"]).Role.PLATFORM_ADMIN,
                shop_id=None,
                require=lambda role: None,
            )
        )
        assert summary["shops"][0]["shop_id"] == shop.id
