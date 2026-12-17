#!/usr/bin/env python3
"""Seed suggested service plans (trial/starter/pro/business), idempotent.

Existing plans are left untouched; edit price/limits afterwards through
/platform_plan_edit. Usage:
    CONFIRM_SEED_PLANS=yes python scripts/seed_plans.py
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from sell_bot.config import get_settings  # noqa: E402
from sell_bot.crypto import SecretCipher  # noqa: E402
from sell_bot.db.session import create_engine, create_session_factory  # noqa: E402
from sell_bot.security.roles import Actor, Role  # noqa: E402
from sell_bot.services.platform import PlatformService  # noqa: E402


async def _main() -> int:
    if os.environ.get("CONFIRM_SEED_PLANS") != "yes":
        print("Refusing to seed: set CONFIRM_SEED_PLANS=yes to confirm.")
        return 2
    settings = get_settings()
    admin_ids = sorted(settings.platform_admin_ids)
    if not admin_ids:
        print("Set PLATFORM_ADMIN_TELEGRAM_IDS first.")
        return 2
    engine = create_engine(settings.database_url)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            plans = await PlatformService(
                session, SecretCipher(settings.master_key_bytes)
            ).seed_default_plans(Actor(admin_ids[0], Role.PLATFORM_ADMIN, None))
            await session.commit()
            for plan in plans:
                print(f"plan #{plan.id} {plan.name} {plan.price_vnd} VND/month")
    finally:
        await engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
