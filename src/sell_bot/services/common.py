"""Shared helpers: time, money formatting, shop state, plan limits."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.db.models import ServicePlan, Shop
from sell_bot.services.errors import (
    NotFoundError,
    PlanFeatureError,
    PlanLimitError,
    ShopClosedError,
)

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def utcnow() -> datetime:
    return datetime.now(UTC)


def aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; stored values are always UTC."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def format_money(amount_vnd: int) -> str:
    sign = "-" if amount_vnd < 0 else ""
    return f"{sign}{abs(amount_vnd):,}".replace(",", ".") + "đ"


def format_datetime_vn(value: datetime | None) -> str:
    if value is None:
        return "-"
    return aware(value).astimezone(VN_TZ).strftime("%d/%m/%Y %H:%M")


async def get_shop(session: AsyncSession, shop_id: int) -> Shop:
    shop = await session.get(Shop, shop_id)
    if shop is None:
        raise NotFoundError("shop not found")
    return shop


def shop_can_sell(shop: Shop, *, now: datetime | None = None) -> bool:
    if shop.status == "locked" or not shop.is_open:
        return False
    expires = aware(shop.plan_expires_at)
    return expires is None or expires > (now or utcnow())


async def require_shop_can_sell(session: AsyncSession, shop_id: int) -> Shop:
    shop = await get_shop(session, shop_id)
    if not shop_can_sell(shop):
        raise ShopClosedError("shop is not open for selling")
    return shop


async def plan_limits(session: AsyncSession, shop: Shop) -> dict:
    if shop.plan_id is None:
        return {}
    plan = await session.get(ServicePlan, shop.plan_id)
    return dict(plan.limits or {}) if plan else {}


async def enforce_limit(
    session: AsyncSession, shop: Shop, limit_key: str, model, extra: int = 1
) -> None:
    """Block creating beyond the plan limit; missing limit means unlimited."""
    limits = await plan_limits(session, shop)
    limit = limits.get(limit_key)
    if limit is None:
        return
    count = await session.scalar(
        select(func.count()).select_from(model).where(model.shop_id == shop.id)
    )
    if int(count or 0) + extra > int(limit):
        raise PlanLimitError(limit_key, int(limit))


async def feature_enabled(session: AsyncSession, shop: Shop, feature: str) -> bool:
    """Feature flags live in plan limits JSON; missing flag means enabled.

    Shops without a plan keep every feature (legacy/trial behaviour); a plan
    opts out explicitly with {"features": {"partner_api": false}}.
    """
    limits = await plan_limits(session, shop)
    features = limits.get("features") or {}
    return bool(features.get(feature, True))


async def require_feature(session: AsyncSession, shop: Shop, feature: str) -> None:
    if not await feature_enabled(session, shop, feature):
        raise PlanFeatureError(feature)
