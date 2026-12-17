"""Suggested default service plans (seed data, fully editable afterwards).

Prices are a starting suggestion for Vietnamese digital-goods shops; the
platform admin can change price/limits/features at any time through bot
commands. Nothing in selling logic reads these constants directly.
"""

from __future__ import annotations

ALL_FEATURES = (
    "promo",
    "flash_sale",
    "referral",
    "loyalty",
    "mini_app",
    "public_api",
    "webhook",
    "partner_api",
    "google_sheets",
    "google_drive_backup",
    "vcb_direct",
    "stars",
    "broadcast",
)


def _features(**overrides: bool) -> dict:
    features = {name: True for name in ALL_FEATURES}
    features.update(overrides)
    return features


# name -> (monthly price VND, limits). None limit = unlimited (key absent).
DEFAULT_PLANS: dict[str, tuple[int, dict]] = {
    "trial": (
        0,
        {
            "max_categories": 5,
            "max_products": 20,
            "max_variants": 60,
            "max_stock_items": 500,
            "max_orders_per_month": 100,
            "max_broadcasts_per_month": 2,
            "max_broadcast_recipients": 200,
            "max_partners": 0,
            "max_staff": 1,
            "features": _features(
                partner_api=False,
                public_api=False,
                webhook=False,
                vcb_direct=False,
                google_drive_backup=False,
            ),
        },
    ),
    "starter": (
        99000,
        {
            "max_categories": 10,
            "max_products": 100,
            "max_variants": 300,
            "max_stock_items": 5000,
            "max_orders_per_month": 1000,
            "max_broadcasts_per_month": 4,
            "max_broadcast_recipients": 1000,
            "max_partners": 3,
            "max_staff": 2,
            "features": _features(vcb_direct=False),
        },
    ),
    "pro": (
        249000,
        {
            "max_categories": 50,
            "max_products": 1000,
            "max_variants": 5000,
            "max_stock_items": 100000,
            "max_orders_per_month": 10000,
            "max_broadcasts_per_month": 20,
            "max_broadcast_recipients": 10000,
            "max_partners": 50,
            "max_staff": 10,
            "features": _features(),
        },
    ),
    "business": (
        599000,
        {
            # No numeric caps: full options, priority support is a business
            # promise recorded in docs, not a code path.
            "features": _features(),
        },
    ),
}
