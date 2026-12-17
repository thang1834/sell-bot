"""Partner API: auth, wholesale pricing, idempotent orders, isolation."""

import base64
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from sqlalchemy import select

from sell_bot.crypto import SecretCipher
from sell_bot.db.models import PartnerApiKey
from sell_bot.services.partner import PartnerService
from sell_bot.web.miniapp import register_web_routes
from tests.test_phase1_services import make_shop, make_variant

CIPHER = SecretCipher(base64.b64decode(base64.b64encode(b"k" * 32)))


async def _setup(session_factory, *, rate_limit=60, slug="partner-shop"):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug=slug, owner_id=100)
        _c, _cat, _p, variant = await make_variant(
            session,
            shop,
            owner,
            price=30000,
            stock=[f"acc-{i}|pw" for i in range(30)],
        )
        svc = PartnerService(session, shop.id, CIPHER)
        partner = await svc.create_partner(owner, "dai-ly-1", "Đại lý 1")
        await svc.adjust_balance(owner, partner.id, 1_000_000, "nạp đầu")
        _key, raw_key = await svc.create_api_key(owner, partner.id, "main")
        await svc.set_wholesale_tier(owner, variant.id, 10, 28000)
        await svc.set_wholesale_tier(owner, variant.id, 25, 26000)
        await svc.set_min_order_qty(owner, variant.id, 2)
        await session.commit()
        ids = (shop.id, variant.id, partner.id, owner)
    settings = SimpleNamespace(
        default_language="vi",
        public_api_rate_limit_per_minute=120,
        partner_api_rate_limit_per_minute=rate_limit,
        stock_reservation_ttl_minutes=15,
        payment_intent_ttl_minutes=30,
    )
    app = web.Application()
    register_web_routes(app, settings, session_factory, CIPHER)
    return ids, raw_key, app


async def test_partner_api_flow(session_factory):
    (shop_id, variant_id, partner_id, _owner), raw_key, app = await _setup(session_factory)
    headers = {"X-API-Key": raw_key}
    async with TestClient(TestServer(app)) as client:
        # Auth failures.
        assert (await client.get("/api/partner/products")).status == 401
        bad = await client.get("/api/partner/products", headers={"X-API-Key": "sbp_nope"})
        assert bad.status == 401 and (await bad.json())["success"] is False

        products = await client.get("/api/partner/products", headers=headers)
        assert products.status == 200
        item = (await products.json())["data"][0]
        assert item["id"] == variant_id and item["price"] == 30000
        assert item["stock"] == 30 and item["minimumOrderQuantity"] == 2
        assert item["wholesale_tiers"] == [
            {"minQuantity": 10, "unitPrice": 28000},
            {"minQuantity": 25, "unitPrice": 26000},
        ]
        detail = await client.get(f"/api/partner/products/{variant_id}", headers=headers)
        assert detail.status == 200
        assert (await client.get("/api/partner/products/99999", headers=headers)).status == 404

        balance = await client.get("/api/partner/balance", headers=headers)
        assert (await balance.json())["data"] == {"balance": 1_000_000, "currency": "VND"}

        # Missing idempotency key / below min qty / invalid qty.
        no_key = await client.post(
            "/api/partner/orders", headers=headers, json={"productId": variant_id, "qty": 10}
        )
        assert no_key.status == 422
        below = await client.post(
            "/api/partner/orders",
            headers={**headers, "Idempotency-Key": "k-below"},
            json={"productId": variant_id, "qty": 1},
        )
        assert below.status == 422
        invalid = await client.post(
            "/api/partner/orders",
            headers={**headers, "Idempotency-Key": "k-invalid"},
            json={"productId": variant_id, "qty": "10"},
        )
        assert invalid.status == 422

        # Wholesale order: 10 x 28.000, delivered immediately.
        created = await client.post(
            "/api/partner/orders",
            headers={**headers, "Idempotency-Key": "order-1"},
            json={"productId": variant_id, "qty": 10},
        )
        assert created.status == 201, await created.text()
        data = (await created.json())["data"]
        assert data["totalAmount"] == 280_000 and data["status"] == "completed"
        assert len(data["items"][0]["accounts"]) == 10
        order_id = data["orderId"]

        # Replay same key: same order, no second debit/delivery.
        replay = await client.post(
            "/api/partner/orders",
            headers={**headers, "Idempotency-Key": "order-1"},
            json={"productId": variant_id, "qty": 10},
        )
        assert replay.status == 200
        assert (await replay.json())["data"]["orderId"] == order_id
        balance = await client.get("/api/partner/balance", headers=headers)
        assert (await balance.json())["data"]["balance"] == 720_000

        history = await client.get("/api/partner/orders-history?page=1&perPage=1", headers=headers)
        hist = (await history.json())["data"]
        assert hist["pagination"]["total"] == 1 and hist["items"][0]["orderId"] == order_id
        one = await client.get(f"/api/partner/orders/{order_id}", headers=headers)
        assert one.status == 200
        assert (await client.get("/api/partner/orders/99999", headers=headers)).status == 404

        # Insufficient balance (25 x 26.000 = 650.000 ok, then drain).
        big = await client.post(
            "/api/partner/orders",
            headers={**headers, "Idempotency-Key": "order-2"},
            json={"productId": variant_id, "qty": 20},
        )
        assert big.status == 201  # 20 x 28.000 = 560.000, balance 160.000 left
        poor = await client.post(
            "/api/partner/orders",
            headers={**headers, "Idempotency-Key": "order-3"},
            json={"productId": variant_id, "qty": 10},
        )
        assert poor.status == 402


async def test_partner_suspended_revoked_and_isolation(session_factory):
    (shop_id, variant_id, partner_id, owner), raw_key, app = await _setup(session_factory)
    async with session_factory() as session:
        svc = PartnerService(session, shop_id, CIPHER)
        other = await svc.create_partner(owner, "dai-ly-2", "Đại lý 2")
        await svc.adjust_balance(owner, other.id, 500_000)
        _k, other_key = await svc.create_api_key(owner, other.id)
        # Key stored hashed only.
        stored = await session.scalar(select(PartnerApiKey).where(PartnerApiKey.id == _k.id))
        assert raw_key not in stored.key_hash and len(stored.key_hash) == 64
        await session.commit()
        other_id = other.id
    async with TestClient(TestServer(app)) as client:
        created = await client.post(
            "/api/partner/orders",
            headers={"X-API-Key": raw_key, "Idempotency-Key": "iso-1"},
            json={"productId": variant_id, "qty": 2},
        )
        order_id = (await created.json())["data"]["orderId"]
        # Other partner cannot see this order.
        seen = await client.get(f"/api/partner/orders/{order_id}", headers={"X-API-Key": other_key})
        assert seen.status == 404
        # Suspend -> 403 everywhere.
        async with session_factory() as session:
            await PartnerService(session, shop_id, CIPHER).set_partner_status(
                owner, partner_id, "suspended"
            )
            await session.commit()
        suspended = await client.get("/api/partner/balance", headers={"X-API-Key": raw_key})
        assert suspended.status == 403
        # Resume, then revoke key -> 401.
        async with session_factory() as session:
            svc = PartnerService(session, shop_id, CIPHER)
            await svc.set_partner_status(owner, partner_id, "active")
            key_row = await session.scalar(
                select(PartnerApiKey).where(PartnerApiKey.partner_id == partner_id)
            )
            await svc.revoke_api_key(owner, key_row.id)
            await session.commit()
        revoked = await client.get("/api/partner/balance", headers={"X-API-Key": raw_key})
        assert revoked.status == 401
        assert other_id != partner_id


async def test_partner_rate_limit_and_stock(session_factory):
    (_shop, variant_id, _partner, _owner), raw_key, app = await _setup(
        session_factory, rate_limit=3
    )
    async with TestClient(TestServer(app)) as client:
        headers = {"X-API-Key": raw_key}
        for _ in range(3):
            assert (await client.get("/api/partner/balance", headers=headers)).status == 200
        assert (await client.get("/api/partner/balance", headers=headers)).status == 429

    # Out of stock -> 409 (fresh app/limiter).
    (_s2, variant2, _p2, _o2), raw2, app2 = await _setup(session_factory, slug="partner-shop-2")
    async with TestClient(TestServer(app2)) as client:
        resp = await client.post(
            "/api/partner/orders",
            headers={"X-API-Key": raw2, "Idempotency-Key": "too-many"},
            json={"productId": variant2, "qty": 31},
        )
        assert resp.status == 409


@pytest.mark.parametrize(
    "qty,unit", [(2, 30000), (9, 30000), (10, 28000), (24, 28000), (25, 26000)]
)
async def test_wholesale_unit_price_tiers(session_factory, qty, unit):
    (shop_id, variant_id, _partner, _owner), _raw, _app = await _setup(session_factory)
    async with session_factory() as session:
        from sell_bot.db.models import Variant

        variant = await session.get(Variant, variant_id)
        price = await PartnerService(session, shop_id, CIPHER).wholesale_unit_price(variant, qty)
        assert price == unit
