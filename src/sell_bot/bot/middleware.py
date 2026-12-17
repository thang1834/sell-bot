"""Middleware: resolve shop from the receiving bot, rate-limit per user/shop."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from sell_bot.cache import RateLimiter
from sell_bot.i18n import translate

logger = logging.getLogger(__name__)


class ShopContextMiddleware(BaseMiddleware):
    """Inject ``shop_id`` derived from the bot that received the update.

    The platform bot maps to ``shop_id=None``. Updates for a bot that is not
    linked to an active shop are dropped instead of guessing a tenant.
    """

    def __init__(self, bot_shop_map: dict[int, int | None]) -> None:
        self._bot_shop_map = bot_shop_map

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        bot = data.get("bot")
        bot_id = bot.id if bot is not None else None
        if bot_id not in self._bot_shop_map:
            logger.warning("dropping update for unlinked bot id=%s", bot_id)
            if isinstance(event, Message):
                await event.answer(translate("unknown_shop_bot"))
            elif isinstance(event, CallbackQuery):
                await event.answer(translate("unknown_shop_bot"), show_alert=True)
            return None
        data["shop_id"] = self._bot_shop_map[bot_id]
        return await handler(event, data)


class RateLimitMiddleware(BaseMiddleware):
    def __init__(self, limiter: RateLimiter) -> None:
        self._limiter = limiter

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is not None:
            action = "callback" if isinstance(event, CallbackQuery) else "message"
            allowed = await self._limiter.allow(data.get("shop_id"), user.id, action)
            if not allowed:
                text = translate("rate_limited")
                if isinstance(event, CallbackQuery):
                    await event.answer(text, show_alert=True)
                elif isinstance(event, Message):
                    await event.answer(text)
                return None
        return await handler(event, data)
