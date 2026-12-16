"""Phase 2 service tests: admin, warranty, promo, broadcast, reports, recon."""

import base64
from datetime import timedelta

import pytest
from sqlalchemy import select

from sell_bot.crypto import SecretCipher
from sell_bot.db.models import AuditLog, Customer, Delivery
from sell_bot.security.roles import Actor, PermissionDenied, Role
from sell_bot.services.common import utcnow
from sell_bot.services.engagement import EngagementService
from sell_bot.services.errors import InvalidStateError, PlanLimitError
from sell_bot.services.manual_reconciliation import ManualReconciliationService
from sell_bot.services.orders import OrderService
from sell_bot.services.promos import PromoService
from sell_bot.services.reports import ReportService
from sell_bot.services.wallet import WalletService
from sell_bot.services.warranty import WarrantyService, refund_amount
from tests.test_phase1_services import make_customer, make_shop, make_variant

CIPHER = SecretCipher(base64.b64decode(base64.b64encode(b"k" * 32)))


async def funded_customer(session, shop_id, telegram_id=200, amount=500000):
    customer = await make_customer(session, shop_id, telegram_id)
    await WalletService(session, shop_id).credit(
        customer.id, amount, kind="topup", idempotency_key=f"seed:{shop_id}:{telegram_id}"
    )
    await session.commit()
    return customer


async def test_admin_crud_price_visibility_and_stock_void(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="admin-shop", owner_id=100)
        catalog, category, product, variant = await make_variant(
            session, shop, owner, stock=["acc-1", "acc-2"]
        )
        staff = Actor(101, Role.SHOP_STAFF, shop.id)
        session.expunge_all()
        with pytest.raises(PermissionDenied):
            await catalog.update_variant(staff, variant.id, price_vnd=1)
        await session.rollback()
        updated = await catalog.update_variant(
            owner, variant.id, price_vnd=60000, max_qty_per_customer=3
        )
        assert updated.price_vnd == 60000 and updated.max_qty_per_customer == 3
        await catalog.update_category(owner, category.id, name="AI mới", sort_order=5)
        await catalog.update_product(owner, product.id, is_visible=False)
        await session.commit()
        detail = await catalog.stock_detail()
        assert detail[0]["available"] == 2
        items = await catalog.list_stock_items(variant.id)
        voided = await catalog.void_stock_item(owner, items[0].id, reason="lỗi")
        assert voided.status == "void" and voided.void_reason == "lỗi"
        await session.commit()
        # Sold items cannot be voided.
        customer = await funded_customer(session, shop.id)
        await catalog.update_product(owner, product.id, is_visible=True)
        await session.commit()
        result = await OrderService(session, shop.id, CIPHER).buy_with_wallet(
            customer.id, variant.id, 1, idempotency_key="buy-1"
        )
        await session.commit()
        sold_id = result.deliveries[0].stock_item_id
        session.expunge_all()
        with pytest.raises(InvalidStateError):
            await catalog.void_stock_item(owner, sold_id, reason="x")
        await session.rollback()
        actions = set((await session.execute(select(AuditLog.action))).scalars())
        assert {"variant_updated", "stock_voided"} <= actions


async def test_warranty_replace_refund_reject_and_kbh(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="warranty-shop", owner_id=100)
        _catalog, _cat, _prod, variant = await make_variant(
            session, shop, owner, price=30000, stock=["a1", "a2", "a3", "a4"]
        )
        customer = await funded_customer(session, shop.id)
        orders = OrderService(session, shop.id, CIPHER)
        warranty = WarrantyService(session, shop.id, CIPHER)
        bought = await orders.buy_with_wallet(customer.id, variant.id, 2, idempotency_key="w-buy")
        await session.commit()
        first, second = bought.deliveries
        ticket = await warranty.create_ticket(customer.id, first.id, "không đăng nhập được")
        ticket_id, first_id, second_id = ticket.ticket.id, first.id, second.id
        await session.commit()
        session.expunge_all()
        with pytest.raises(InvalidStateError):
            await warranty.create_ticket(customer.id, first_id, "trùng")
        await session.rollback()
        replaced = await warranty.replace(owner, ticket_id)
        await session.commit()
        assert replaced.contents and replaced.ticket.status == "replaced"
        old = await session.get(Delivery, first_id)
        assert old.status == "replaced" and old.replaced_by_delivery_id
        # Refund second item: BHF pro-rata, roughly full price right after sale.
        ticket2 = await warranty.create_ticket(customer.id, second_id, "hỏng")
        ticket2_id = ticket2.ticket.id
        await session.commit()
        balance_before = await WalletService(session, shop.id).balance(customer.id)
        refunded = await warranty.refund(owner, ticket2_id)
        await session.commit()
        assert 29000 <= refunded.ticket.refund_vnd <= 30000
        balance_after = await WalletService(session, shop.id).balance(customer.id)
        assert balance_after - balance_before == refunded.ticket.refund_vnd
        session.expunge_all()
        with pytest.raises(InvalidStateError):
            await warranty.refund(owner, ticket2_id)
        await session.rollback()
        # KBH variant: ticket creation is refused with a clear reason.
        _c, _cat2, _p2, kbh = await make_variant(
            session, shop, owner, price=10000, stock=["k1"], warranty="none"
        )
        bought_kbh = await orders.buy_with_wallet(customer.id, kbh.id, 1, idempotency_key="kbh-buy")
        await session.commit()
        session.expunge_all()
        with pytest.raises(InvalidStateError, match="KBH"):
            await warranty.create_ticket(customer.id, bought_kbh.deliveries[0].id, "lỗi")
        await session.rollback()


async def test_refund_amount_prorata():
    class V:
        warranty_kind = "full"
        duration_days = 30
        warranty_days = None

    class D:
        warranty_expires_at = utcnow() + timedelta(days=15)

    assert 14000 <= refund_amount(V(), 30000, D()) <= 15000


async def test_promo_limits_scope_and_release(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="promo-shop", owner_id=100)
        _c, _cat, _prod, variant = await make_variant(
            session, shop, owner, price=100000, stock=["p1", "p2", "p3"]
        )
        promos = PromoService(session, shop.id)
        await promos.create_promo(
            owner,
            code="sale10",
            kind="percent",
            value=10,
            max_uses=1,
            max_uses_per_customer=1,
            variant_ids=[variant.id],
        )
        await session.commit()
        customer = await funded_customer(session, shop.id)
        orders = OrderService(session, shop.id, CIPHER)
        result = await orders.buy_with_wallet(
            customer.id, variant.id, 1, idempotency_key="promo-1", promo_code="SALE10"
        )
        await session.commit()
        assert result.order.discount_vnd == 10000
        assert result.order.total_vnd == 90000
        # Global limit exhausted for the next customer too.
        other = await funded_customer(session, shop.id, telegram_id=201)
        session.expunge_all()
        with pytest.raises(InvalidStateError):
            await orders.buy_with_wallet(
                other.id, variant.id, 1, idempotency_key="promo-2", promo_code="SALE10"
            )
        await session.rollback()
        # Transfer order reserves a use; cancelling releases it.
        await promos.create_promo(owner, code="FIX20", kind="fixed", value=20000, max_uses=1)
        await session.commit()
        pending = await orders.buy_with_transfer(
            other.id, variant.id, 1, idempotency_key="promo-3", promo_code="FIX20"
        )
        await session.commit()
        assert pending.order.total_vnd == 80000
        await orders.cancel_pending_order(other.id, pending.order.id)
        await session.commit()
        refreshed = await promos.quote(
            "FIX20", customer_id=other.id, variant_id=variant.id, subtotal_vnd=100000
        )
        assert refreshed[1] == 20000


async def test_stock_alert_once_and_broadcast_isolation_optout(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(
            session,
            slug="engage-shop",
            owner_id=100,
            limits={"max_broadcasts_per_month": 1},
        )
        other_shop, _other_owner = await make_shop(session, slug="engage-other", owner_id=300)
        _c, _cat, _prod, variant = await make_variant(session, shop, owner, stock=[])
        customer = await make_customer(session, shop.id, 200)
        opted_out = await make_customer(session, shop.id, 201)
        foreign = await make_customer(session, other_shop.id, 200)
        engagement = EngagementService(session, shop.id)
        await engagement.subscribe_stock_alert(customer.id, variant.id)
        await engagement.set_broadcast_opt_out(opted_out.id, True)
        await session.commit()
        recipients = await engagement.claim_stock_alert_recipients(variant.id)
        await session.commit()
        assert [c.id for c in recipients] == [customer.id]
        # Second restock wave: nobody left to spam.
        assert await engagement.claim_stock_alert_recipients(variant.id) == []
        await session.commit()
        plan = await engagement.create_broadcast(owner, "Khuyến mãi")
        await session.commit()
        recipient_ids = {d.customer_id for d in plan.deliveries}
        assert recipient_ids == {customer.id}
        assert foreign.id not in recipient_ids
        campaign = await engagement.mark_broadcast_result(plan.deliveries[0].id, sent=True)
        await session.commit()
        assert campaign.status == "done" and campaign.sent_count == 1
        session.expunge_all()
        with pytest.raises(PlanLimitError):
            await engagement.create_broadcast(owner, "Lần hai")
        await session.rollback()


async def test_block_and_purchase_limit(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="block-shop", owner_id=100)
        catalog, _cat, _prod, variant = await make_variant(
            session, shop, owner, stock=["b1", "b2", "b3"]
        )
        variant_id = variant.id
        await catalog.update_variant(owner, variant_id, max_qty_per_customer=1)
        await session.commit()
        customer = await funded_customer(session, shop.id)
        orders = OrderService(session, shop.id, CIPHER)
        await orders.buy_with_wallet(customer.id, variant_id, 1, idempotency_key="lim-1")
        await session.commit()
        session.expunge_all()
        with pytest.raises(InvalidStateError, match="limit per customer"):
            await orders.buy_with_wallet(customer.id, variant_id, 1, idempotency_key="lim-2")
        await session.rollback()
        engagement = EngagementService(session, shop.id)
        await engagement.block_customer(owner, customer.id, reason="spam")
        await session.commit()
        session.expunge_all()
        with pytest.raises(InvalidStateError, match="blocked"):
            await orders.create_topup_intent(customer.id, 50000)
        await session.rollback()
        await engagement.unblock_customer(owner, customer.id)
        await session.commit()
        assert (await session.get(Customer, customer.id)).is_blocked is False


async def test_manual_reconciliation_credit_assign_dedupe(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="recon-shop", owner_id=100)
        _c, _cat, _prod, variant = await make_variant(
            session, shop, owner, price=50000, stock=["r1"]
        )
        customer = await make_customer(session, shop.id, 200)
        manual = ManualReconciliationService(session, shop.id, CIPHER)
        case = await manual.open_case(
            owner,
            bank_tx_id="tx-wrong-code",
            amount_vnd=70000,
            description="chuyen sai ma",
            customer_id=customer.id,
        )
        case_id = case.id
        await session.commit()
        session.expunge_all()
        with pytest.raises(InvalidStateError):
            await manual.open_case(owner, bank_tx_id="tx-wrong-code", amount_vnd=70000)
        await session.rollback()
        credited = await manual.credit_wallet(owner, case_id)
        await session.commit()
        assert credited.case.status == "credited"
        assert await WalletService(session, shop.id).balance(customer.id) == 70000
        session.expunge_all()
        with pytest.raises(InvalidStateError):
            await manual.credit_wallet(owner, case_id)
        await session.rollback()
        # Assign a transfer to a pending order intent and deliver.
        orders = OrderService(session, shop.id, CIPHER)
        pending = await orders.buy_with_transfer(
            customer.id, variant.id, 1, idempotency_key="recon-order"
        )
        await session.commit()
        case2 = await manual.open_case(
            owner,
            bank_tx_id="tx-short",
            amount_vnd=50000,
            payment_code=pending.intent.code,
        )
        await session.commit()
        assigned = await manual.assign_to_intent(owner, case2.id)
        await session.commit()
        assert assigned.case.status == "assigned"
        assert assigned.contents == ["r1"]
        assert assigned.checkout.order.status == "delivered"


async def test_report_export_audit_and_platform_isolation(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="report-shop", owner_id=100)
        other_shop, other_owner = await make_shop(session, slug="report-other", owner_id=300)
        _c, _cat, _prod, variant = await make_variant(
            session, shop, owner, price=40000, stock=["x1", "x2"]
        )
        customer = await funded_customer(session, shop.id, amount=200000)
        await OrderService(session, shop.id, CIPHER).buy_with_wallet(
            customer.id, variant.id, 1, idempotency_key="rep-1"
        )
        await session.commit()
        reports = ReportService(session, shop.id, CIPHER)
        report = await reports.shop_report(owner, days=30)
        assert report["revenue_vnd"] == 40000
        assert report["orders_paid"] == 1
        assert report["topup_vnd"] == 200000
        assert report["stock"]["available"] == 1
        assert b"revenue_vnd" in reports.report_csv(report)
        assert b"40000" in await reports.orders_csv(owner)
        # Other shop owner cannot read this shop's report/audit/export.
        session.expunge_all()
        with pytest.raises((InvalidStateError, PermissionDenied)):
            await reports.shop_report(other_owner, days=30)
        await session.rollback()
        data = await reports.export_shop_data(owner)
        await session.commit()
        assert data["shop"]["id"] == shop.id
        assert "content" not in data["stock"][0]
        assert all("token" not in str(row).lower() for row in data["customers"])
        with_stock = await reports.export_shop_data(owner, include_stock_contents=True)
        await session.commit()
        assert {row.get("content") for row in with_stock["stock"]} == {"x1", "x2"}
        logs = await reports.audit_logs(owner, action="shop_data_exported")
        assert len(logs) == 2
        lookup = await reports.customer_wallet_lookup(owner, 200)
        assert lookup["balance_vnd"] == 160000
        admin = Actor(1, Role.PLATFORM_ADMIN, None)
        platform = await ReportService(session, 0, CIPHER).platform_report(admin)
        assert {row["shop_id"] for row in platform["shops"]} >= {shop.id, other_shop.id}
        assert all("stock" not in row for row in platform["shops"])


def test_backup_restore_commands():
    import importlib.util
    from pathlib import Path

    def load(name):
        spec = importlib.util.spec_from_file_location(name, f"scripts/{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    backup = load("backup_db")
    restore = load("restore_db")
    cmd = backup.backup_command("postgresql+asyncpg://u:p@host/db", Path("/tmp/x.dump"))
    assert cmd[0] == "pg_dump" and cmd[-1] == "postgresql://u:p@host/db"
    assert restore.verify_command(Path("/tmp/x.dump"))[:2] == ["pg_restore", "--list"]
    assert "--clean" in restore.restore_command("postgresql://u:p@h/db", Path("/tmp/x.dump"))


async def test_phase2_router_registered():
    from sell_bot.bot.handlers_phase2 import router
    from sell_bot.i18n import STRINGS

    assert router.name == "phase2"
    for key in ("btn_promo", "btn_ticket", "btn_stock_alert", "broadcast_footer"):
        assert STRINGS[key]["vi"] and STRINGS[key]["en"]
