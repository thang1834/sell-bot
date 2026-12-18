"""Background reconciliation worker: expire stale intents, poll GAS per shop.

Every job is idempotent: reconciliation dedupes by bank transaction and
expiry only touches still-pending rows.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sell_bot.config import Settings
from sell_bot.crypto import SecretCipher
from sell_bot.db.models import Shop
from sell_bot.payments.adapter import PaymentAdapter
from sell_bot.payments.vcb_direct import choose_adapter
from sell_bot.services.notifications import ShopEvent
from sell_bot.services.orders import CheckoutResult, OrderService
from sell_bot.services.public_api import PublicApiService

logger = logging.getLogger(__name__)

# Called with (shop_id, customer_id or None, result) for customer/owner notices.
ResultNotifier = Callable[[int, int | None, CheckoutResult], Awaitable[None]]


async def reconcile_all_shops(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    adapter: PaymentAdapter,
    *,
    notify: ResultNotifier | None = None,
    reservation_ttl_minutes: int = 15,
    payment_ttl_minutes: int = 30,
    settings: Settings | None = None,
) -> dict[str, int]:
    stats = {"shops": 0, "checked": 0, "matched": 0, "expired_intents": 0, "webhooks_delivered": 0}
    async with session_factory() as session:
        shop_ids = list(
            (
                await session.execute(
                    select(Shop.id).where(Shop.status != "locked", Shop.is_open.is_(True))
                )
            ).scalars()
        )
    for shop_id in shop_ids:
        stats["shops"] += 1
        async with session_factory() as session:
            service = OrderService(
                session,
                shop_id,
                cipher,
                reservation_ttl_minutes=reservation_ttl_minutes,
                payment_ttl_minutes=payment_ttl_minutes,
            )
            expired = await service.expire_stale()
            stats["expired_intents"] += expired["expired_intents"]
            intents = await service.pending_intents()
            await session.commit()
        for intent in intents:
            stats["checked"] += 1
            async with session_factory() as session:
                service = OrderService(
                    session,
                    shop_id,
                    cipher,
                    reservation_ttl_minutes=reservation_ttl_minutes,
                    payment_ttl_minutes=payment_ttl_minutes,
                )
                try:
                    chosen = adapter
                    if settings is not None:
                        chosen = await choose_adapter(session, shop_id, cipher, settings, adapter)
                    result = await service.reconcile_intent(intent.id, chosen)
                    await session.commit()
                except Exception:
                    await session.rollback()
                    logger.exception("reconciliation failed shop=%s intent=%s", shop_id, intent.id)
                    continue
            if result is not None and not result.already_processed:
                stats["matched"] += 1
                if notify is not None:
                    await notify(shop_id, intent.customer_id, result)
        async with session_factory() as session:
            try:
                dispatched = await PublicApiService(
                    session, shop_id, cipher
                ).dispatch_due_webhooks()
                await session.commit()
                stats["webhooks_delivered"] += dispatched["delivered"]
            except Exception:
                await session.rollback()
                logger.exception("webhook dispatch failed shop=%s", shop_id)
    return stats


async def run_worker_loop(
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
    adapter: PaymentAdapter,
    *,
    interval_seconds: int,
    notify: ResultNotifier | None = None,
    reservation_ttl_minutes: int = 15,
    payment_ttl_minutes: int = 30,
    settings: Settings | None = None,
) -> None:
    while True:
        try:
            stats = await reconcile_all_shops(
                session_factory,
                cipher,
                adapter,
                notify=notify,
                reservation_ttl_minutes=reservation_ttl_minutes,
                payment_ttl_minutes=payment_ttl_minutes,
                settings=settings,
            )
            logger.info("reconciliation sweep: %s", stats)
            if settings is not None and settings.google_configured:
                from sell_bot.services.google_sync import (
                    google_client_from_settings,
                    sync_due_shops,
                )

                google_stats = await sync_due_shops(
                    session_factory,
                    cipher,
                    google_client_from_settings(settings),
                    default_interval_minutes=settings.google_sync_interval_minutes,
                )
                if google_stats["due"]:
                    logger.info("google sheets sync sweep: %s", google_stats)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("reconciliation sweep failed")
        await asyncio.sleep(interval_seconds)


__all__ = ["CheckoutResult", "ShopEvent", "reconcile_all_shops", "run_worker_loop"]
