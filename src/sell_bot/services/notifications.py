"""Shop-owner notification events (feature 24).

Services return events; the bot layer delivers them to shop owners/staff so
business logic stays testable without Telegram.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.db.models import ShopMember


@dataclass
class ShopEvent:
    kind: str  # new_order | topup | low_stock | awaiting_delivery
    shop_id: int
    text: str
    order_id: int | None = None


async def shop_member_telegram_ids(session: AsyncSession, shop_id: int) -> list[int]:
    result = await session.execute(
        select(ShopMember.telegram_user_id).where(ShopMember.shop_id == shop_id)
    )
    return [int(value) for value in result.scalars()]
