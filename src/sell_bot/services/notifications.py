"""Shop-owner notification events (feature 24).

Services return coded events with parameters; the bot/worker layer renders
them in each recipient's language via i18n, so business logic stays
language-free and testable without Telegram.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.db.models import Customer, ShopMember
from sell_bot.i18n import translate

_EVENT_KEYS = {
    "new_order_wallet": "event_new_order_wallet",
    "new_order_transfer": "event_new_order_transfer",
    "awaiting_delivery": "event_awaiting_delivery",
    "low_stock": "event_low_stock",
    "topup": "event_topup",
    "warranty_ticket": "event_warranty_ticket",
}


@dataclass
class ShopEvent:
    kind: str  # new_order_wallet | topup | low_stock | awaiting_delivery | ...
    shop_id: int
    params: dict = field(default_factory=dict)
    order_id: int | None = None
    # Legacy free-text fallback; new code passes params instead.
    text: str = ""

    def render(self, language: str = "vi") -> str:
        key = _EVENT_KEYS.get(self.kind)
        if key is None:
            return self.text
        return translate(key, language, **self.params)


async def shop_member_telegram_ids(session: AsyncSession, shop_id: int) -> list[int]:
    result = await session.execute(
        select(ShopMember.telegram_user_id).where(ShopMember.shop_id == shop_id)
    )
    return [int(value) for value in result.scalars()]


async def recipient_language(
    session: AsyncSession, shop_id: int, telegram_user_id: int, default: str = "vi"
) -> str:
    language = await session.scalar(
        select(Customer.language).where(
            Customer.shop_id == shop_id,
            Customer.telegram_user_id == telegram_user_id,
        )
    )
    return language or default
