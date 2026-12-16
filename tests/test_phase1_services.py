"""Phase 1 service tests: platform, catalog, stock, wallet, orders, reconcile."""

import base64

import pytest
from sqlalchemy import select

from sell_bot.crypto import SecretCipher
from sell_bot.db.models import Customer, LedgerEntry, Shop
from sell_bot.payments.mock import MockBankTransfer, MockGasAdapter, MockGasEndpoint
from sell_bot.security.roles import Actor, Role
from sell_bot.services.catalog import CatalogService
from sell_bot.services.errors import (
    InsufficientBalanceError,
    NotFoundError,
    OutOfStockError,
    PlanLimitError,
)
from sell_bot.services.orders import OrderService
from sell_bot.services.platform import PlatformService
from sell_bot.services.wallet import WalletService

CIPHER = SecretCipher(base64.b64decode(base64.b64encode(b"k" * 32)))
ADMIN = Actor(1, Role.PLATFORM_ADMIN, None)
GAS_SECRET = "test-gas-secret"


async def make_shop(session, slug="shop-a", owner_id=100, limits=None):
    platform = PlatformService(session, CIPHER)
    plan = await platform.create_plan(ADMIN, f"plan-{slug}", 0, limits or {})
    shop = await platform.create_shop(
        ADMIN, name=slug, slug=slug, owner_telegram_id=owner_id, plan_id=plan.id
    )
    owner = Actor(owner_id, Role.SHOP_OWNER, shop.id)
    await platform.attach_bot_token(
        owner, shop.id, "123:test-token",
        verifier=lambda token: _fake_bot(shop.id),
    )
    await platform.set_payment_config(
        owner, shop.id, bank_code="970436", account_no="0123456789",
        account_name="SHOP A", gas_endpoint="https://example.com/gas",
        gas_shared_secret=GAS_SECRET,
    )
    await platform.open_shop(owner, shop.id)
    await session.commit()
    return shop, owner


async def _fake_bot(shop_id):
    return 900000 + shop_id, f"bot{shop_id}"


async def make_customer(session, shop_id, telegram_id=200):
    customer = Customer(
        shop_id=shop_id, telegram_user_id=telegram_id, display_name="Buyer",
        language="vi", language_chosen=True,
    )
    session.add(customer)
    await session.flush()
    return customer


async def make_variant(session, shop, owner, *, price=50000, stock=(), delivery="account",
                       warranty="full", duration_days=30):
    catalog = CatalogService(session, shop.id, CIPHER)
    category = await catalog.create_category(owner, "AI")
    product = await catalog.create_product(owner, category.id, "ChatGPT Plus")
    variant = await catalog.create_variant(
        owner, product.id, price_vnd=price, duration_label="1 tháng",
        duration_days=duration_days, warranty_kind=warranty, delivery_kind=delivery,
    )
    if stock:
        await catalog.import_stock(owner, variant.id, list(stock))
    await session.commit()
    return catalog, category, product, variant


async def test_platform_plan_limits_and_lock(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, limits={"max_products": 1})
        catalog = CatalogService(session, shop.id, CIPHER)
        category = await catalog.create_category(owner, "AI")
        await catalog.create_product(owner, category.id, "P1")
        with pytest.raises(PlanLimitError):
            await catalog.create_product(owner, category.id, "P2")
        platform = PlatformService(session, CIPHER)
        await platform.set_shop_locked(ADMIN, shop.id, True)
        await session.commit()
        locked = await session.get(Shop, shop.id)
        assert locked.status == "locked" and locked.is_open is False
        await platform.assign_plan(ADMIN, shop.id, locked.plan_id, 30)
        await session.commit()
        # Renewing a plan does not silently unlock a locked shop.
        assert (await session.get(Shop, shop.id)).status == "locked"
        await platform.set_shop_locked(ADMIN, shop.id, False)
        await session.commit()
        assert (await session.get(Shop, shop.id)).status in ("trial", "active")


async def test_onboarding_requires_bot_and_payment(session_factory):
    async with session_factory() as session:
        platform = PlatformService(session, CIPHER)
        shop = await platform.create_shop(
            ADMIN, name="B", slug="shop-b", owner_telegram_id=101
        )
        owner = Actor(101, Role.SHOP_OWNER, shop.id)
        with pytest.raises(Exception, match="missing"):
            await platform.open_shop(owner, shop.id)
        status = await platform.onboarding_status(shop.id)
        assert status["bot_attached"] is False
        # GAS ping through mock adapter with signed probe.
        shop2, owner2 = await make_shop(session, slug="shop-c", owner_id=102)
        endpoint = MockGasEndpoint(shared_secret=GAS_SECRET)
        assert await platform.check_gas_connection(
            owner2, shop2.id, MockGasAdapter(endpoint)
        )


async def test_stock_import_dedupe_and_isolation(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session)
        other, other_owner = await make_shop(session, slug="shop-other", owner_id=103)
        catalog, _cat, _prod, variant = await make_variant(session, shop, owner)
        result = await catalog.import_stock(
            owner, variant.id, ["acc1|pw", "acc1|pw", "", "acc2|pw"]
        )
        assert (result.added, result.duplicates, result.blank) == (2, 1, 1)
        again = await catalog.import_stock(owner, variant.id, ["acc1|pw"])
        assert again.added == 0 and again.duplicates == 1
        assert await catalog.available_stock(variant.id) == 2
        # Same content in another shop is a different tenant pool.
        other_catalog, _c, _p, other_variant = await make_variant(
            session, other, other_owner, stock=["acc1|pw"]
        )
        assert await other_catalog.available_stock(other_variant.id) == 1
        with pytest.raises(NotFoundError):
            await other_catalog.get_variant(variant.id)


async def test_browse_pagination_search_filter(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session)
        catalog = CatalogService(session, shop.id, CIPHER)
        category = await catalog.create_category(owner, "AI")
        for index in range(10):
            product = await catalog.create_product(
                owner, category.id, f"Tool {index}", sort_order=index
            )
            variant = await catalog.create_variant(
                owner, product.id, price_vnd=10000 + index
            )
            if index % 2 == 0:
                await catalog.import_stock(owner, variant.id, [f"key-{index}"])
        await session.commit()
        page1 = await catalog.browse_products(category_id=category.id, page=1)
        page2 = await catalog.browse_products(category_id=category.id, page=2)
        assert len(page1.items) == 8 and len(page2.items) == 2
        assert page1.total_pages == 2 and page1.total == 10
        found = await catalog.browse_products(query="Tool 3")
        assert [c.product.name for c in found.items] == ["Tool 3"]
        in_stock = await catalog.browse_products(in_stock_only=True)
        assert in_stock.total == 5


async def test_wallet_ledger_idempotent_and_never_negative(session_factory):
    async with session_factory() as session:
        shop, _owner = await make_shop(session)
        customer = await make_customer(session, shop.id)
        wallet = WalletService(session, shop.id)
        entry, created = await wallet.credit(
            customer.id, 100000, kind="topup", idempotency_key="tx-1"
        )
        assert created and entry.balance_after_vnd == 100000
        again, created = await wallet.credit(
            customer.id, 100000, kind="topup", idempotency_key="tx-1"
        )
        assert not created and again.id == entry.id
        await wallet.debit(customer.id, 40000, kind="purchase", idempotency_key="o-1")
        with pytest.raises(InsufficientBalanceError):
            await wallet.debit(customer.id, 70000, kind="purchase", idempotency_key="o-2")
        await session.commit()
        assert await wallet.balance(customer.id) == 60000
        assert await wallet.verify_balance(customer.id)
        entries = list((await session.execute(select(LedgerEntry))).scalars())
        assert len(entries) == 2


async def test_buy_with_wallet_delivers_and_is_idempotent(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session)
        _c, _cat, _p, variant = await make_variant(
            session, shop, owner, stock=["acc|pw", "acc2|pw"]
        )
        customer = await make_customer(session, shop.id)
        wallet = WalletService(session, shop.id)
        await wallet.credit(customer.id, 200000, kind="topup", idempotency_key="seed")
        orders = OrderService(session, shop.id, CIPHER)
        result = await orders.buy_with_wallet(
            customer.id, variant.id, 1, idempotency_key="buy-1"
        )
        await session.commit()
        assert result.order.status == "delivered"
        assert result.contents == ["acc|pw"]
        assert result.deliveries[0].warranty_expires_at is not None
        assert await wallet.balance(customer.id) == 150000
        repeat = await orders.buy_with_wallet(
            customer.id, variant.id, 1, idempotency_key="buy-1"
        )
        assert repeat.already_processed and repeat.contents == ["acc|pw"]
        assert await wallet.balance(customer.id) == 150000
        detail = await orders.order_detail(customer.id, result.order.id)
        assert detail.contents == ["acc|pw"]
        with pytest.raises(NotFoundError):
            await orders.order_detail(customer.id + 999, result.order.id)


async def test_reservation_blocks_second_buyer_and_expires(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session)
        catalog, _cat, _p, variant = await make_variant(
            session, shop, owner, stock=["only-one"]
        )
        first = await make_customer(session, shop.id, 201)
        second = await make_customer(session, shop.id, 202)
        orders = OrderService(session, shop.id, CIPHER, reservation_ttl_minutes=15)
        variant_id = variant.id
        checkout = await orders.buy_with_transfer(
            first.id, variant_id, 1, idempotency_key="t-1"
        )
        intent_id = checkout.intent.id
        await session.commit()
        assert checkout.intent is not None and checkout.intent.code.startswith("NAP")
        assert await catalog.available_stock(variant_id) == 0
        with pytest.raises(OutOfStockError):
            await orders.buy_with_transfer(
                second.id, variant_id, 1, idempotency_key="t-2"
            )
        await session.rollback()
        # Force expiry, then stock returns and the order expires.
        from datetime import timedelta

        from sell_bot.services.common import utcnow

        from sell_bot.db.models import PaymentIntent

        intent = await session.get(PaymentIntent, intent_id)
        intent.expires_at = utcnow() - timedelta(minutes=1)
        for item in (await session.execute(select(__import__(
            "sell_bot.db.models", fromlist=["StockItem"]).StockItem))).scalars():
            item.reserved_until = utcnow() - timedelta(minutes=1)
        await session.commit()
        stats = await orders.expire_stale()
        await session.commit()
        assert stats["expired_orders"] == 1
        assert await catalog.available_stock(variant_id) == 1


async def test_transfer_reconcile_dedupe_and_topup(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session)
        _c, _cat, _p, variant = await make_variant(
            session, shop, owner, stock=["acc|pw"]
        )
        customer = await make_customer(session, shop.id)
        orders = OrderService(session, shop.id, CIPHER)
        checkout = await orders.buy_with_transfer(
            customer.id, variant.id, 1, idempotency_key="t-9"
        )
        topup = await orders.create_topup_intent(customer.id, 80000)
        await session.commit()
        endpoint = MockGasEndpoint(
            shared_secret=GAS_SECRET,
            transfers=[
                MockBankTransfer("bank-1", checkout.intent.code, 50000),
                MockBankTransfer("bank-2", topup.code, 80000),
            ],
        )
        adapter = MockGasAdapter(endpoint)
        result = await orders.reconcile_intent(checkout.intent.id, adapter)
        await session.commit()
        assert result.order.status == "delivered" and result.contents == ["acc|pw"]
        # Re-running reconciliation never delivers or credits twice.
        repeat = await orders.reconcile_intent(checkout.intent.id, adapter)
        assert repeat.already_processed
        topup_result = await orders.reconcile_intent(topup.id, adapter)
        await session.commit()
        assert topup_result.events[0].kind == "topup"
        wallet = WalletService(session, shop.id)
        assert await wallet.balance(customer.id) == 80000
        repeat_topup = await orders.reconcile_intent(topup.id, adapter)
        assert repeat_topup.already_processed
        assert await wallet.balance(customer.id) == 80000


async def test_manual_delivery_flow(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session)
        _c, _cat, _p, variant = await make_variant(
            session, shop, owner, delivery="manual", price=30000
        )
        customer = await make_customer(session, shop.id)
        wallet = WalletService(session, shop.id)
        await wallet.credit(customer.id, 100000, kind="topup", idempotency_key="seed-m")
        orders = OrderService(session, shop.id, CIPHER)
        result = await orders.buy_with_wallet(
            customer.id, variant.id, 1, idempotency_key="m-1"
        )
        await session.commit()
        assert result.order.status == "awaiting_delivery"
        assert [o.id for o in await orders.awaiting_delivery_orders()] == [result.order.id]
        delivered = await orders.deliver_manually(owner, result.order.id, ["slot-info"])
        await session.commit()
        assert delivered.order.status == "delivered"
        detail = await orders.order_detail(customer.id, result.order.id)
        assert detail.contents == ["slot-info"]
        my, total = await orders.my_orders(customer.id)
        assert total == 1 and my[0].id == result.order.id
