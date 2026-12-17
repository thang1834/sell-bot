"""Entrypoint: ``python -m sell_bot`` (polling or webhook per configuration)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from sell_bot.bot.app import build_fleet, build_http_app, run_polling, run_webhook
from sell_bot.cache import create_redis
from sell_bot.config import TelegramMode, get_settings
from sell_bot.crypto import SecretCipher
from sell_bot.db.models import Customer
from sell_bot.db.session import create_engine, create_session_factory
from sell_bot.i18n import translate
from sell_bot.logging_setup import setup_logging
from sell_bot.payments.gas import GasPaymentAdapter
from sell_bot.services.notifications import recipient_language, shop_member_telegram_ids
from sell_bot.services.worker import run_worker_loop

logger = logging.getLogger(__name__)


async def _healthcheck() -> int:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    redis = create_redis(settings.redis_url)
    try:
        async with engine.connect() as connection:
            await connection.exec_driver_sql("SELECT 1")
        await redis.ping()
    finally:
        await engine.dispose()
        await redis.aclose()
    print("ok")
    return 0


async def _run() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    redis = create_redis(settings.redis_url)
    cipher = SecretCipher(settings.master_key_bytes)
    try:
        fleet = await build_fleet(settings, session_factory, redis, cipher)
        bots_by_shop = {
            shop_id: bot
            for bot in fleet.bots
            for bot_id, shop_id in fleet.bot_shop_map.items()
            if bot.id == bot_id and shop_id is not None
        }

        async def notify(shop_id, customer_id, result):
            bot = bots_by_shop.get(shop_id)
            if bot is None:
                return
            async with session_factory() as session:
                owner_ids = await shop_member_telegram_ids(session, shop_id)
                customer = await session.get(Customer, customer_id) if customer_id else None
                owner_languages = {
                    telegram_id: await recipient_language(
                        session, shop_id, telegram_id, settings.default_language
                    )
                    for telegram_id in owner_ids
                }
            for event in result.events:
                for telegram_id in owner_ids:
                    try:
                        await bot.send_message(
                            telegram_id, event.render(owner_languages[telegram_id])
                        )
                    except Exception:
                        logger.info("owner notify skipped shop=%s", shop_id)
            if customer is not None and result.contents:
                text = "\n".join(
                    [translate("order_delivered_notice", customer.language, order=result.order.id)]
                    + [f"<code>{content}</code>" for content in result.contents]
                )
                try:
                    await bot.send_message(customer.telegram_user_id, text)
                except Exception:
                    logger.info("delivery notify skipped shop=%s", shop_id)

        worker = asyncio.create_task(
            run_worker_loop(
                session_factory,
                cipher,
                GasPaymentAdapter(),
                interval_seconds=settings.reconciliation_interval_seconds,
                notify=notify,
                reservation_ttl_minutes=settings.stock_reservation_ttl_minutes,
                payment_ttl_minutes=settings.payment_intent_ttl_minutes,
                settings=settings,
            )
        )
        http_runner = None
        try:
            if settings.telegram_mode is TelegramMode.WEBHOOK:
                await run_webhook(settings, fleet)
            else:
                if settings.mini_app_base_url:
                    from aiohttp import web

                    http_runner = web.AppRunner(build_http_app(settings, fleet))
                    await http_runner.setup()
                    site = web.TCPSite(http_runner, settings.webhook_host, settings.webhook_port)
                    await site.start()
                    logger.info(
                        "mini app/api http server on %s:%d",
                        settings.webhook_host,
                        settings.webhook_port,
                    )
                await run_polling(fleet)
        finally:
            worker.cancel()
            if http_runner is not None:
                await http_runner.cleanup()
    finally:
        await engine.dispose()
        await redis.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="sell-bot")
    parser.add_argument(
        "--healthcheck", action="store_true", help="check database and Redis, then exit"
    )
    args = parser.parse_args()
    if args.healthcheck:
        sys.exit(asyncio.run(_healthcheck()))
    asyncio.run(_run())


if __name__ == "__main__":
    main()
