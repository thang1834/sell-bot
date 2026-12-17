"""Multibot application assembly: one process serves every shop bot.

Shop bot tokens are decrypted from the database at startup. Polling is used
for development; webhook mode serves one path per bot behind a reverse
proxy and verifies Telegram's secret token header.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiohttp import web
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sell_bot.bot.handlers import router
from sell_bot.bot.handlers_admin import router as admin_router
from sell_bot.bot.handlers_google import router as google_router
from sell_bot.bot.handlers_partner import router as partner_router
from sell_bot.bot.handlers_phase1 import router as phase1_router
from sell_bot.bot.handlers_phase2 import router as phase2_router
from sell_bot.bot.handlers_phase3 import router as phase3_router
from sell_bot.bot.middleware import RateLimitMiddleware, ShopContextMiddleware
from sell_bot.cache import RateLimiter
from sell_bot.config import Settings, TelegramMode
from sell_bot.crypto import SecretCipher
from sell_bot.db.repositories import PlatformRepository
from sell_bot.payments.gas import GasPaymentAdapter
from sell_bot.web.miniapp import register_web_routes

logger = logging.getLogger(__name__)


@dataclass
class BotFleet:
    dispatcher: Dispatcher
    bots: list[Bot]
    bot_shop_map: dict[int, int | None]
    session_factory: async_sessionmaker[AsyncSession] | None = None
    cipher: SecretCipher | None = None


def _make_bot(token: str) -> Bot:
    return Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))


async def build_fleet(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    redis: Redis,
    cipher: SecretCipher,
) -> BotFleet:
    platform_bot = _make_bot(settings.platform_bot_token)
    platform_me = await platform_bot.get_me()
    bots: list[Bot] = [platform_bot]
    bot_shop_map: dict[int, int | None] = {platform_me.id: None}

    async with session_factory() as session:
        shop_bots = await PlatformRepository(session).list_active_shop_bots()
    for shop_bot in shop_bots:
        token = cipher.decrypt(shop_bot.token_encrypted)
        bots.append(_make_bot(token))
        bot_shop_map[shop_bot.telegram_bot_id] = shop_bot.shop_id
    logger.info("loaded %d bots (%d shop bots)", len(bots), len(shop_bots))

    dispatcher = Dispatcher(storage=RedisStorage(redis))
    dispatcher.workflow_data.update(
        session_factory=session_factory,
        settings=settings,
        cipher=cipher,
        payment_adapter=GasPaymentAdapter(),
        sensitive_rate_limiter=RateLimiter(redis, 10),
    )
    dispatcher.update.outer_middleware(ShopContextMiddleware(bot_shop_map))
    dispatcher.update.outer_middleware(
        RateLimitMiddleware(RateLimiter(redis, settings.rate_limit_per_minute))
    )
    dispatcher.include_router(admin_router)
    dispatcher.include_router(google_router)
    dispatcher.include_router(partner_router)
    dispatcher.include_router(phase3_router)
    dispatcher.include_router(phase2_router)
    dispatcher.include_router(phase1_router)
    dispatcher.include_router(router)
    return BotFleet(
        dispatcher=dispatcher,
        bots=bots,
        bot_shop_map=bot_shop_map,
        session_factory=session_factory,
        cipher=cipher,
    )


async def run_polling(fleet: BotFleet) -> None:
    await fleet.dispatcher.start_polling(*fleet.bots)


def build_http_app(settings: Settings, fleet: BotFleet) -> web.Application:
    """Mini App + public API routes; webhook handlers added in webhook mode."""
    app = web.Application()
    if fleet.session_factory is not None and fleet.cipher is not None:
        register_web_routes(app, settings, fleet.session_factory, fleet.cipher)
    return app


def build_webhook_app(settings: Settings, fleet: BotFleet) -> web.Application:
    if settings.telegram_mode is not TelegramMode.WEBHOOK:
        raise ValueError("webhook app requires TELEGRAM_MODE=webhook")
    app = build_http_app(settings, fleet)
    for bot in fleet.bots:
        handler = SimpleRequestHandler(
            dispatcher=fleet.dispatcher, bot=bot, secret_token=settings.webhook_secret
        )
        handler.register(app, path=f"/webhook/{bot.id}")
    setup_application(app, fleet.dispatcher, bots=fleet.bots)
    return app


async def register_webhooks(settings: Settings, fleet: BotFleet) -> None:
    base = settings.webhook_base_url.rstrip("/")
    for bot in fleet.bots:
        await bot.set_webhook(
            url=f"{base}/webhook/{bot.id}",
            secret_token=settings.webhook_secret,
            drop_pending_updates=False,
        )
    logger.info("registered webhooks for %d bots", len(fleet.bots))


async def run_webhook(settings: Settings, fleet: BotFleet) -> None:
    await register_webhooks(settings, fleet)
    app = build_webhook_app(settings, fleet)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, settings.webhook_host, settings.webhook_port)
    await site.start()
    logger.info("webhook server listening on %s:%d", settings.webhook_host, settings.webhook_port)
    try:
        await fleet.dispatcher.emit_startup(bots=fleet.bots)
        # Block until the process is stopped by the supervisor.
        import asyncio

        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
