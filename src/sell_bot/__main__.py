"""Entrypoint: ``python -m sell_bot`` (polling or webhook per configuration)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from sell_bot.bot.app import build_fleet, run_polling, run_webhook
from sell_bot.cache import create_redis
from sell_bot.config import TelegramMode, get_settings
from sell_bot.crypto import SecretCipher
from sell_bot.db.session import create_engine, create_session_factory
from sell_bot.logging_setup import setup_logging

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
        if settings.telegram_mode is TelegramMode.WEBHOOK:
            await run_webhook(settings, fleet)
        else:
            await run_polling(fleet)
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
