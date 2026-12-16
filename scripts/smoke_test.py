#!/usr/bin/env python3
"""Post-deploy smoke checks for a trial sell-bot deployment.

Checks, each reported as PASS/FAIL with a non-zero exit on any failure:
settings load, database, Redis, public HTTPS base URL, Telegram webhook
info for every active shop bot (tokens are decrypted in memory only and
never printed), and a signed GAS reconciliation probe per shop payment
config (a fake payment code must answer not_found or a clear error code).

Usage inside the app container: python scripts/smoke_test.py
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import aiohttp  # noqa: E402
from sqlalchemy import select  # noqa: E402

from sell_bot.cache import create_redis  # noqa: E402
from sell_bot.config import Settings, get_settings  # noqa: E402
from sell_bot.crypto import SecretCipher  # noqa: E402
from sell_bot.db.models import Shop, ShopBot, ShopPaymentConfig  # noqa: E402
from sell_bot.db.session import create_engine, create_session_factory  # noqa: E402
from sell_bot.payments.adapter import (  # noqa: E402
    PaymentAdapter,
    PaymentCheckRequest,
    PaymentStatus,
)
from sell_bot.payments.gas import GasPaymentAdapter  # noqa: E402


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""


async def _http_status(url: str) -> int:
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url) as response:
            return response.status


async def _telegram_webhook_info(token: str) -> dict:
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(
            f"https://api.telegram.org/bot{token}/getWebhookInfo"
        ) as response:
            data = await response.json(content_type=None)
    if not data.get("ok"):
        raise RuntimeError("Telegram getWebhookInfo returned not ok")
    return data.get("result") or {}


async def collect_checks(
    settings: Settings,
    session_factory,
    cipher: SecretCipher,
    *,
    gas_adapter: PaymentAdapter | None = None,
    http_status=_http_status,
    telegram_webhook_info=_telegram_webhook_info,
    redis_ping=None,
) -> list[CheckResult]:
    checks: list[CheckResult] = []

    try:
        async with session_factory() as session:
            await session.execute(select(Shop.id).limit(1))
        checks.append(CheckResult("database", True, "SELECT ok"))
    except Exception as exc:  # noqa: BLE001 - smoke report, not app flow
        checks.append(CheckResult("database", False, type(exc).__name__))
        return checks

    try:
        if redis_ping is not None:
            await redis_ping()
        else:
            redis = create_redis(settings.redis_url)
            try:
                await redis.ping()
            finally:
                await redis.aclose()
        checks.append(CheckResult("redis", True, "PING ok"))
    except Exception as exc:  # noqa: BLE001
        checks.append(CheckResult("redis", False, type(exc).__name__))

    base_url = (settings.mini_app_base_url or settings.webhook_base_url).rstrip("/")
    if base_url.startswith("https://"):
        try:
            status = await http_status(base_url + "/")
            checks.append(
                CheckResult("https-base-url", status < 500, f"HTTP {status}")
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(CheckResult("https-base-url", False, type(exc).__name__))
    else:
        checks.append(CheckResult("https-base-url", False, "no https base URL configured"))

    async with session_factory() as session:
        bots = list(
            (
                await session.execute(
                    select(ShopBot, Shop.slug)
                    .join(Shop, Shop.id == ShopBot.shop_id)
                    .where(ShopBot.is_active.is_(True))
                )
            ).all()
        )
        configs = list(
            (
                await session.execute(
                    select(ShopPaymentConfig, Shop.slug)
                    .join(Shop, Shop.id == ShopPaymentConfig.shop_id)
                    .where(ShopPaymentConfig.is_active.is_(True))
                )
            ).all()
        )

    if not bots:
        checks.append(CheckResult("shop-bots", False, "no active shop bot onboarded yet"))
    for shop_bot, slug in bots:
        try:
            info = await telegram_webhook_info(cipher.decrypt(shop_bot.token_encrypted))
            url = str(info.get("url") or "")
            pending = info.get("pending_update_count", 0)
            ok = url.startswith("https://") and f"/webhook/{shop_bot.telegram_bot_id}" in url
            checks.append(
                CheckResult(
                    f"webhook:{slug}",
                    ok,
                    f"url set={bool(url)} pending={pending}",
                )
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(CheckResult(f"webhook:{slug}", False, type(exc).__name__))

    adapter = gas_adapter or GasPaymentAdapter()
    if not configs:
        checks.append(
            CheckResult("gas-reconciler", False, "no shop payment config onboarded yet")
        )
    for config, slug in configs:
        try:
            result = await adapter.check_payment(
                PaymentCheckRequest(
                    shop_code=slug,
                    payment_code="NAPSMOKETEST",
                    amount_vnd=1000,
                    created_after=datetime.now(UTC),
                ),
                endpoint=config.gas_endpoint,
                shared_secret=cipher.decrypt(config.gas_secret_encrypted),
            )
            # A structured not_found is the healthy answer for a fake code;
            # a structured error is reachable-but-misconfigured, so it is
            # reported as FAIL with its code for the operator to fix.
            ok = result.status is PaymentStatus.NOT_FOUND
            detail = result.status.value
            if result.error_code:
                detail += f" ({result.error_code})"
            checks.append(CheckResult(f"gas:{slug}", ok, detail))
        except Exception as exc:  # noqa: BLE001
            checks.append(CheckResult(f"gas:{slug}", False, type(exc).__name__))
    return checks


async def _main() -> int:
    try:
        settings = get_settings()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL settings: {exc}")
        return 1
    print("PASS settings: loaded")
    engine = create_engine(settings.database_url)
    factory = create_session_factory(engine)
    try:
        checks = await collect_checks(
            settings, factory, SecretCipher(settings.master_key_bytes)
        )
    finally:
        await engine.dispose()
    failed = 0
    for check in checks:
        print(f"{'PASS' if check.ok else 'FAIL'} {check.name}: {check.detail}")
        failed += 0 if check.ok else 1
    print(f"Smoke test: {len(checks) - failed}/{len(checks)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
