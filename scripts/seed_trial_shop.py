#!/usr/bin/env python3
"""Seed one trial shop with clearly-fake catalogue data for a trial deploy.

Idempotent by shop slug: re-running reuses the plan/shop/category/product/
variant and stock deduplication skips already-imported fake items. It does
NOT attach a bot token or payment config and does NOT open the shop; those
need real values through the onboarding flow.

Refuses to run unless CONFIRM_SEED_TRIAL_SHOP=yes is set explicitly.

Usage inside the app container:
    CONFIRM_SEED_TRIAL_SHOP=yes python scripts/seed_trial_shop.py
Optional env: TRIAL_SHOP_CODE (default trial-shop),
TRIAL_OWNER_TELEGRAM_ID (default: first PLATFORM_ADMIN_TELEGRAM_IDS entry).
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from sell_bot.config import get_settings  # noqa: E402
from sell_bot.crypto import SecretCipher  # noqa: E402
from sell_bot.db.models import Category, Product, ServicePlan, Shop, Variant  # noqa: E402
from sell_bot.db.session import create_engine, create_session_factory  # noqa: E402
from sell_bot.security.roles import Actor, Role  # noqa: E402
from sell_bot.services.catalog import CatalogService  # noqa: E402
from sell_bot.services.platform import PlatformService  # noqa: E402

PLAN_NAME = "trial"
CATEGORY_NAME = "Dữ liệu thử"
PRODUCT_NAME = "Sản phẩm thử (dữ liệu giả)"
FAKE_STOCK = [f"TRIAL-FAKE-ITEM-{index:03d} (du lieu gia, khong ban that)" for index in range(1, 6)]


async def seed_trial_shop(
    session: AsyncSession,
    cipher: SecretCipher,
    *,
    shop_code: str = "trial-shop",
    owner_telegram_id: int,
) -> dict:
    """Create or reuse the trial shop and its fake catalogue; returns ids."""
    admin = Actor(owner_telegram_id, Role.PLATFORM_ADMIN, None)
    platform = PlatformService(session, cipher)

    plan = await session.scalar(select(ServicePlan).where(ServicePlan.name == PLAN_NAME))
    if plan is None:
        plan = await platform.create_plan(
            admin,
            PLAN_NAME,
            0,
            {"max_categories": 10, "max_products": 50, "max_stock_items": 1000},
        )

    shop = await session.scalar(select(Shop).where(Shop.slug == shop_code))
    if shop is None:
        shop = await platform.create_shop(
            admin,
            name="Shop thử",
            slug=shop_code,
            owner_telegram_id=owner_telegram_id,
            plan_id=plan.id,
            trial_days=30,
        )
    owner = Actor(owner_telegram_id, Role.SHOP_OWNER, shop.id)
    catalog = CatalogService(session, shop.id, cipher)

    category = await session.scalar(
        select(Category).where(Category.shop_id == shop.id, Category.name == CATEGORY_NAME)
    )
    if category is None:
        category = await catalog.create_category(owner, CATEGORY_NAME)
    product = await session.scalar(
        select(Product).where(Product.shop_id == shop.id, Product.name == PRODUCT_NAME)
    )
    if product is None:
        product = await catalog.create_product(
            owner,
            category.id,
            PRODUCT_NAME,
            description="Sản phẩm mẫu giá nhỏ để mua thử end-to-end. Kho là dữ liệu giả.",
        )
    variant = await session.scalar(
        select(Variant).where(Variant.shop_id == shop.id, Variant.product_id == product.id)
    )
    if variant is None:
        variant = await catalog.create_variant(
            owner,
            product.id,
            price_vnd=10000,
            label="1 tháng · BHF · dữ liệu giả",
            duration_label="1 tháng",
            duration_days=30,
            warranty_kind="full",
            delivery_kind="key",
        )
    imported = await catalog.import_stock(owner, variant.id, FAKE_STOCK)
    await session.commit()
    return {
        "shop_id": shop.id,
        "shop_code": shop.slug,
        "plan_id": plan.id,
        "category_id": category.id,
        "product_id": product.id,
        "variant_id": variant.id,
        "stock_added": imported.added,
        "stock_duplicates": imported.duplicates,
        "is_open": shop.is_open,
    }


async def _main() -> int:
    if os.environ.get("CONFIRM_SEED_TRIAL_SHOP") != "yes":
        print("Refusing to seed: set CONFIRM_SEED_TRIAL_SHOP=yes to confirm.")
        return 2
    settings = get_settings()
    owner_id = os.environ.get("TRIAL_OWNER_TELEGRAM_ID", "")
    if not owner_id and settings.platform_admin_ids:
        owner_id = str(sorted(settings.platform_admin_ids)[0])
    if not owner_id.isdigit():
        print("Set TRIAL_OWNER_TELEGRAM_ID or PLATFORM_ADMIN_TELEGRAM_IDS.")
        return 2
    engine = create_engine(settings.database_url)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            result = await seed_trial_shop(
                session,
                SecretCipher(settings.master_key_bytes),
                shop_code=os.environ.get("TRIAL_SHOP_CODE", "trial-shop"),
                owner_telegram_id=int(owner_id),
            )
    finally:
        await engine.dispose()
    print(f"Trial shop ready: {result}")
    print(
        "Next: onboard the shop bot token + VietQR + GAS endpoint in "
        "Telegram, then open the shop and buy the fake 10.000d item."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
