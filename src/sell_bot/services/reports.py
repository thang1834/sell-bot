"""Shop/platform reports, audit lookup and shop data export (32, 35, 36).

Reports are read-only aggregates over orders and the ledger. Platform
reports never include stock contents or customer-level detail.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.crypto import SecretCipher
from sell_bot.db.models import (
    AuditLog,
    Category,
    Customer,
    LedgerEntry,
    Order,
    OrderItem,
    Product,
    StockItem,
    Variant,
    Wallet,
    WarrantyTicket,
)
from sell_bot.security.roles import Actor, Role, record_admin_action
from sell_bot.services.common import aware, get_shop, utcnow
from sell_bot.services.errors import InvalidStateError, NotFoundError

PAID_STATUSES = ("paid", "awaiting_delivery", "delivered")


class ReportService:
    def __init__(
        self, session: AsyncSession, shop_id: int, cipher: SecretCipher | None = None
    ) -> None:
        self._session = session
        self._shop_id = shop_id
        self._cipher = cipher

    def _require_staff(self, actor: Actor) -> None:
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_STAFF)

    async def shop_report(self, actor: Actor, *, days: int = 30) -> dict:
        self._require_staff(actor)
        since = utcnow() - timedelta(days=max(1, days))
        shop = await get_shop(self._session, self._shop_id)

        async def scalar(stmt) -> int:
            return int(await self._session.scalar(stmt) or 0)

        revenue = await scalar(
            select(func.coalesce(func.sum(Order.total_vnd), 0)).where(
                Order.shop_id == self._shop_id,
                Order.status.in_(PAID_STATUSES),
                Order.paid_at >= since,
            )
        )
        orders_paid = await scalar(
            select(func.count())
            .select_from(Order)
            .where(
                Order.shop_id == self._shop_id,
                Order.status.in_(PAID_STATUSES),
                Order.paid_at >= since,
            )
        )
        orders_total = await scalar(
            select(func.count())
            .select_from(Order)
            .where(Order.shop_id == self._shop_id, Order.created_at >= since)
        )
        topups = await scalar(
            select(func.coalesce(func.sum(LedgerEntry.amount_vnd), 0)).where(
                LedgerEntry.shop_id == self._shop_id,
                LedgerEntry.kind == "topup",
                LedgerEntry.created_at >= since,
            )
        )
        refunds = await scalar(
            select(func.coalesce(func.sum(LedgerEntry.amount_vnd), 0)).where(
                LedgerEntry.shop_id == self._shop_id,
                LedgerEntry.kind == "warranty_refund",
                LedgerEntry.created_at >= since,
            )
        )
        discounts = await scalar(
            select(func.coalesce(func.sum(Order.discount_vnd), 0)).where(
                Order.shop_id == self._shop_id,
                Order.status.in_(PAID_STATUSES),
                Order.paid_at >= since,
            )
        )
        open_tickets = await scalar(
            select(func.count())
            .select_from(WarrantyTicket)
            .where(WarrantyTicket.shop_id == self._shop_id, WarrantyTicket.status == "open")
        )
        customers = await scalar(
            select(func.count()).select_from(Customer).where(Customer.shop_id == self._shop_id)
        )
        stock_rows = await self._session.execute(
            select(StockItem.status, func.count())
            .where(StockItem.shop_id == self._shop_id)
            .group_by(StockItem.status)
        )
        stock = {status: int(count) for status, count in stock_rows}
        best_rows = await self._session.execute(
            select(OrderItem.product_name, func.sum(OrderItem.qty))
            .join(Order, Order.id == OrderItem.order_id)
            .where(
                Order.shop_id == self._shop_id,
                Order.status.in_(PAID_STATUSES),
                Order.paid_at >= since,
            )
            .group_by(OrderItem.product_name)
            .order_by(func.sum(OrderItem.qty).desc())
            .limit(5)
        )
        return {
            "shop_id": self._shop_id,
            "shop_name": shop.name,
            "days": days,
            "since": since.isoformat(),
            "revenue_vnd": revenue,
            "discount_vnd": discounts,
            "orders_paid": orders_paid,
            "orders_total": orders_total,
            "topup_vnd": topups,
            "warranty_refund_vnd": refunds,
            "open_tickets": open_tickets,
            "customers": customers,
            "stock": stock,
            "best_sellers": [{"product": name, "qty": int(qty)} for name, qty in best_rows],
        }

    async def platform_report(self, actor: Actor, *, days: int = 30) -> dict:
        actor.require(Role.PLATFORM_ADMIN)
        from sell_bot.db.models import Shop

        since = utcnow() - timedelta(days=max(1, days))
        shops = list((await self._session.execute(select(Shop).order_by(Shop.id))).scalars())
        rows = []
        for shop in shops:
            revenue = int(
                await self._session.scalar(
                    select(func.coalesce(func.sum(Order.total_vnd), 0)).where(
                        Order.shop_id == shop.id,
                        Order.status.in_(PAID_STATUSES),
                        Order.paid_at >= since,
                    )
                )
                or 0
            )
            orders_paid = int(
                await self._session.scalar(
                    select(func.count())
                    .select_from(Order)
                    .where(
                        Order.shop_id == shop.id,
                        Order.status.in_(PAID_STATUSES),
                        Order.paid_at >= since,
                    )
                )
                or 0
            )
            rows.append(
                {
                    "shop_id": shop.id,
                    "shop_name": shop.name,
                    "status": shop.status,
                    "is_open": shop.is_open,
                    "plan_expires_at": aware(shop.plan_expires_at).isoformat()
                    if shop.plan_expires_at
                    else None,
                    "revenue_vnd": revenue,
                    "orders_paid": orders_paid,
                }
            )
        return {"days": days, "shops": rows}

    def report_csv(self, report: dict) -> bytes:
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["metric", "value"])
        for key, value in report.items():
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            writer.writerow([key, value])
        return buffer.getvalue().encode("utf-8-sig")

    async def orders_csv(self, actor: Actor, *, days: int = 90) -> bytes:
        self._require_staff(actor)
        since = utcnow() - timedelta(days=max(1, days))
        orders = list(
            (
                await self._session.execute(
                    select(Order)
                    .where(Order.shop_id == self._shop_id, Order.created_at >= since)
                    .order_by(Order.id)
                )
            ).scalars()
        )
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "order_id",
                "customer_id",
                "status",
                "total_vnd",
                "discount_vnd",
                "payment_method",
                "created_at",
                "paid_at",
            ]
        )
        for order in orders:
            writer.writerow(
                [
                    order.id,
                    order.customer_id,
                    order.status,
                    order.total_vnd,
                    order.discount_vnd,
                    order.payment_method,
                    aware(order.created_at).isoformat() if order.created_at else "",
                    aware(order.paid_at).isoformat() if order.paid_at else "",
                ]
            )
        return buffer.getvalue().encode("utf-8-sig")

    # -- Audit / lookup (36) -----------------------------------------------------

    async def audit_logs(
        self, actor: Actor, *, action: str = "", limit: int = 30
    ) -> list[AuditLog]:
        self._require_staff(actor)
        stmt = select(AuditLog).where(AuditLog.shop_id == self._shop_id)
        if action:
            stmt = stmt.where(AuditLog.action == action)
        result = await self._session.execute(
            stmt.order_by(AuditLog.id.desc()).limit(min(limit, 100))
        )
        return list(result.scalars())

    async def customer_wallet_lookup(self, actor: Actor, telegram_user_id: int) -> dict:
        self._require_staff(actor)
        customer = await self._session.scalar(
            select(Customer).where(
                Customer.shop_id == self._shop_id,
                Customer.telegram_user_id == telegram_user_id,
            )
        )
        if customer is None:
            raise NotFoundError("customer not found")
        wallet = await self._session.scalar(
            select(Wallet).where(Wallet.shop_id == self._shop_id, Wallet.customer_id == customer.id)
        )
        entries = list(
            (
                await self._session.execute(
                    select(LedgerEntry)
                    .where(
                        LedgerEntry.shop_id == self._shop_id,
                        LedgerEntry.customer_id == customer.id,
                    )
                    .order_by(LedgerEntry.id.desc())
                    .limit(20)
                )
            ).scalars()
        )
        orders = list(
            (
                await self._session.execute(
                    select(Order)
                    .where(Order.shop_id == self._shop_id, Order.customer_id == customer.id)
                    .order_by(Order.id.desc())
                    .limit(20)
                )
            ).scalars()
        )
        return {
            "customer_id": customer.id,
            "telegram_user_id": customer.telegram_user_id,
            "is_blocked": customer.is_blocked,
            "balance_vnd": wallet.balance_vnd if wallet else 0,
            "ledger": [
                {
                    "id": e.id,
                    "amount_vnd": e.amount_vnd,
                    "balance_after_vnd": e.balance_after_vnd,
                    "kind": e.kind,
                    "ref": f"{e.ref_type}:{e.ref_id}",
                }
                for e in entries
            ],
            "orders": [{"id": o.id, "status": o.status, "total_vnd": o.total_vnd} for o in orders],
        }

    # -- Shop data export (35) -----------------------------------------------------

    async def export_shop_data(self, actor: Actor, *, include_stock_contents: bool = False) -> dict:
        """Owner-only export; secrets/tokens never leave, stock only on request."""
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_OWNER)
        shop = await get_shop(self._session, self._shop_id)

        async def rows(model, fields):
            items = list(
                (
                    await self._session.execute(
                        select(model).where(model.shop_id == self._shop_id).order_by(model.id)
                    )
                ).scalars()
            )
            return [{field: _jsonable(getattr(item, field)) for field in fields} for item in items]

        data = {
            "exported_at": utcnow().isoformat(),
            "shop": {"id": shop.id, "name": shop.name, "slug": shop.slug, "status": shop.status},
            "categories": await rows(Category, ["id", "name", "sort_order", "is_visible"]),
            "products": await rows(
                Product, ["id", "category_id", "name", "description", "sort_order", "is_visible"]
            ),
            "variants": await rows(
                Variant,
                [
                    "id",
                    "product_id",
                    "label",
                    "duration_label",
                    "duration_days",
                    "warranty_kind",
                    "warranty_days",
                    "delivery_kind",
                    "price_vnd",
                    "max_qty_per_order",
                    "max_qty_per_customer",
                    "is_visible",
                ],
            ),
            "customers": await rows(
                Customer,
                ["id", "telegram_user_id", "display_name", "username", "language", "is_blocked"],
            ),
            "wallets": await rows(Wallet, ["id", "customer_id", "balance_vnd"]),
            "ledger_entries": await rows(
                LedgerEntry,
                [
                    "id",
                    "customer_id",
                    "amount_vnd",
                    "balance_after_vnd",
                    "kind",
                    "ref_type",
                    "ref_id",
                    "created_at",
                ],
            ),
            "orders": await rows(
                Order,
                [
                    "id",
                    "customer_id",
                    "status",
                    "total_vnd",
                    "discount_vnd",
                    "payment_method",
                    "created_at",
                    "paid_at",
                    "delivered_at",
                ],
            ),
            "order_items": await rows(
                OrderItem,
                [
                    "id",
                    "order_id",
                    "variant_id",
                    "product_name",
                    "variant_label",
                    "qty",
                    "unit_price_vnd",
                    "warranty_expires_at",
                ],
            ),
            "warranty_tickets": await rows(
                WarrantyTicket,
                [
                    "id",
                    "customer_id",
                    "order_id",
                    "delivery_id",
                    "status",
                    "reason",
                    "resolution",
                    "refund_vnd",
                    "created_at",
                    "resolved_at",
                ],
            ),
        }
        stock_items = list(
            (
                await self._session.execute(
                    select(StockItem)
                    .where(StockItem.shop_id == self._shop_id)
                    .order_by(StockItem.id)
                )
            ).scalars()
        )
        data["stock"] = [
            {
                "id": item.id,
                "variant_id": item.variant_id,
                "status": item.status,
                **(
                    {"content": self._cipher.decrypt(item.content_encrypted)}
                    if include_stock_contents and self._cipher is not None
                    else {}
                ),
            }
            for item in stock_items
        ]
        await record_admin_action(
            self._session,
            actor,
            "shop_data_exported",
            target_type="shop",
            target_id=str(self._shop_id),
            detail={"include_stock_contents": include_stock_contents},
        )
        return data


def _jsonable(value):
    if hasattr(value, "isoformat"):
        return aware(value).isoformat()
    return value
