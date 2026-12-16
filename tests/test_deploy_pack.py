"""Trial-deploy pack: seed script idempotency and smoke checks with mocks."""

import base64
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import func, select

from sell_bot.config import Settings
from sell_bot.crypto import SecretCipher
from sell_bot.db.models import Shop, ShopBot, ShopPaymentConfig, StockItem
from sell_bot.payments.mock import MockGasAdapter, MockGasEndpoint
from sell_bot.security.roles import Actor, Role
from sell_bot.services.platform import PlatformService

ROOT = Path(__file__).resolve().parent.parent
CIPHER = SecretCipher(b"k" * 32)


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


async def test_seed_trial_shop_is_idempotent(session_factory):
    seed = load_script("seed_trial_shop")
    async with session_factory() as session:
        first = await seed.seed_trial_shop(session, CIPHER, owner_telegram_id=111)
        second = await seed.seed_trial_shop(session, CIPHER, owner_telegram_id=111)
        shops = await session.scalar(select(func.count()).select_from(Shop))
        stock = await session.scalar(select(func.count()).select_from(StockItem))
    assert first["shop_code"] == "trial-shop"
    assert first["stock_added"] == 5
    assert second["shop_id"] == first["shop_id"]
    assert second["stock_added"] == 0
    assert second["stock_duplicates"] == 5
    assert shops == 1
    assert stock == 5
    assert first["is_open"] is False  # seeding never opens the shop


def test_seed_refuses_without_explicit_confirmation():
    env = {k: v for k, v in os.environ.items() if k != "CONFIRM_SEED_TRIAL_SHOP"}
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "seed_trial_shop.py")],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert result.returncode == 2
    assert "CONFIRM_SEED_TRIAL_SHOP=yes" in result.stdout


async def test_smoke_checks_pass_with_mocks(session_factory):
    smoke = load_script("smoke_test")
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        encryption_master_key=base64.b64encode(b"k" * 32).decode(),
        platform_bot_token="123456:ABC-DEF",
        webhook_base_url="https://bot.example.com",
        _env_file=None,
    )
    async with session_factory() as session:
        platform = PlatformService(session, CIPHER)
        admin = Actor(111, Role.PLATFORM_ADMIN, None)
        plan = await platform.create_plan(admin, "trial", 0, {})
        shop = await platform.create_shop(
            admin, name="Trial", slug="trial-shop", owner_telegram_id=111, plan_id=plan.id
        )
        owner = Actor(111, Role.SHOP_OWNER, shop.id)

        async def fake_bot(token):
            return 424242, "trial_shop_bot"

        await platform.attach_bot_token(owner, shop.id, "424242:test", verifier=fake_bot)
        await platform.set_payment_config(
            owner,
            shop.id,
            bank_code="970436",
            account_no="0123456789",
            account_name="TRIAL SHOP",
            gas_endpoint="https://example.com/gas",
            gas_shared_secret="smoke-secret",
        )
        await session.commit()
        assert await session.scalar(select(func.count()).select_from(ShopBot)) == 1
        assert await session.scalar(select(func.count()).select_from(ShopPaymentConfig)) == 1

    async def fake_http(url):
        return 200

    async def fake_webhook(token):
        assert token == "424242:test"
        return {"url": "https://bot.example.com/webhook/424242", "pending_update_count": 0}

    async def fake_redis():
        return True

    checks = await smoke.collect_checks(
        settings,
        session_factory,
        CIPHER,
        gas_adapter=MockGasAdapter(MockGasEndpoint("smoke-secret")),
        http_status=fake_http,
        telegram_webhook_info=fake_webhook,
        redis_ping=fake_redis,
    )
    assert checks
    assert all(check.ok for check in checks), checks
    names = {check.name for check in checks}
    assert {"database", "redis", "https-base-url", "webhook:trial-shop", "gas:trial-shop"} <= names
