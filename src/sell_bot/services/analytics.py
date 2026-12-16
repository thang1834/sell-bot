"""Advanced statistics and stock-demand forecasting (feature 44).

Forecasts are deliberately simple and explainable: recent daily sales rate
per variant, days of stock left at that rate, and a suggested reorder
quantity covering a target horizon. No black-box model.
"""

from __future__ import annotations

import math
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.db.models import Order, OrderItem, Product, Shop, StockItem, Variant
from sell_bot.security.roles import Actor, Role
from sell_bot.services.common import aware, utcnow
from sell_bot.services.errors import InvalidStateError

PAID_STATUSES = ("paid", "awaiting_delivery", "delivered")


class AnalyticsService:
    def __init__(self, session: AsyncSession, shop_id: int) -> None:
        self._session = session
        self._shop_id = shop_id

    def _require_staff(self, actor: Actor) -> None:
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_STAFF)

    async def variant_forecast(
        self,
        actor: Actor,
        *,
        window_days: int = 30,
        horizon_days: int = 14,
        safety_days: int = 3,
    ) -> list[dict]:
        """Per-variant sales trend, stock runway and reorder suggestion."""
        self._require_staff(actor)
        window_days = max(1, window_days)
        since = utcnow() - timedelta(days=window_days)
        variants = list(
            (
                await self._session.execute(
                    select(Variant, Product)
                    .join(Product, Product.id == Variant.product_id)
                    .where(Variant.shop_id == self._shop_id)
                    .order_by(Product.name, Variant.id)
                )
            ).all()
        )
        result = []
        for variant, product in variants:
            sold = int(
                await self._session.scalar(
                    select(func.coalesce(func.sum(OrderItem.qty), 0))
                    .join(Order, Order.id == OrderItem.order_id)
                    .where(
                        Order.shop_id == self._shop_id,
                        OrderItem.variant_id == variant.id,
                        Order.status.in_(PAID_STATUSES),
                        Order.paid_at >= since,
                    )
                )
                or 0
            )
            revenue = int(
                await self._session.scalar(
                    select(func.coalesce(func.sum(OrderItem.qty * OrderItem.unit_price_vnd), 0))
                    .join(Order, Order.id == OrderItem.order_id)
                    .where(
                        Order.shop_id == self._shop_id,
                        OrderItem.variant_id == variant.id,
                        Order.status.in_(PAID_STATUSES),
                        Order.paid_at >= since,
                    )
                )
                or 0
            )
            available = int(
                await self._session.scalar(
                    select(func.count())
                    .select_from(StockItem)
                    .where(
                        StockItem.shop_id == self._shop_id,
                        StockItem.variant_id == variant.id,
                        StockItem.status == "available",
                    )
                )
                or 0
            )
            daily_rate = sold / window_days
            days_left = (available / daily_rate) if daily_rate > 0 else None
            target_stock = math.ceil(daily_rate * (horizon_days + safety_days))
            reorder = max(0, target_stock - available)
            result.append(
                {
                    "variant_id": variant.id,
                    "product_name": product.name,
                    "variant_label": " ".join(
                        part for part in [variant.duration_label, variant.label] if part
                    ),
                    "delivery_kind": variant.delivery_kind,
                    "sold_units": sold,
                    "revenue_vnd": revenue,
                    "daily_rate": round(daily_rate, 3),
                    "available_stock": None if variant.delivery_kind == "manual" else available,
                    "days_of_stock_left": round(days_left, 1) if days_left is not None else None,
                    "suggested_reorder_qty": 0 if variant.delivery_kind == "manual" else reorder,
                    "urgency": self._urgency(days_left, sold),
                }
            )
        result.sort(
            key=lambda row: (
                row["days_of_stock_left"] is None,
                row["days_of_stock_left"] or 0,
            )
        )
        return result

    @staticmethod
    def _urgency(days_left: float | None, sold: int) -> str:
        if sold == 0:
            return "no_sales"
        if days_left is None:
            return "unknown"
        if days_left <= 3:
            return "critical"
        if days_left <= 7:
            return "low"
        if days_left <= 14:
            return "watch"
        return "ok"

    async def daily_trend(self, actor: Actor, *, days: int = 14) -> list[dict]:
        """Paid revenue/orders per UTC day, oldest first, gaps filled."""
        self._require_staff(actor)
        days = max(1, min(days, 90))
        since = (utcnow() - timedelta(days=days - 1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        orders = list(
            (
                await self._session.execute(
                    select(Order).where(
                        Order.shop_id == self._shop_id,
                        Order.status.in_(PAID_STATUSES),
                        Order.paid_at >= since,
                    )
                )
            ).scalars()
        )
        buckets = {
            (since + timedelta(days=offset)).date().isoformat(): {
                "date": (since + timedelta(days=offset)).date().isoformat(),
                "orders": 0,
                "revenue_vnd": 0,
            }
            for offset in range(days)
        }
        for order in orders:
            key = aware(order.paid_at).date().isoformat()
            if key in buckets:
                buckets[key]["orders"] += 1
                buckets[key]["revenue_vnd"] += order.total_vnd
        return list(buckets.values())

    async def platform_forecast_summary(self, actor: Actor, *, window_days: int = 30) -> dict:
        """Platform view: shops with critical stock runway (no stock content)."""
        actor.require(Role.PLATFORM_ADMIN)
        shops = list((await self._session.execute(select(Shop).order_by(Shop.id))).scalars())
        rows = []
        for shop in shops:
            forecast = await AnalyticsService(self._session, shop.id).variant_forecast(
                actor, window_days=window_days
            )
            critical = [row for row in forecast if row["urgency"] in ("critical", "low")]
            rows.append(
                {
                    "shop_id": shop.id,
                    "shop_name": shop.name,
                    "variants": len(forecast),
                    "critical_variants": len(critical),
                    "suggested_reorder_units": sum(
                        row["suggested_reorder_qty"] for row in forecast
                    ),
                }
            )
        return {"window_days": window_days, "shops": rows}
