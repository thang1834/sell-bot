"""Plan management: seed, edit, limits/features, members, permissions."""

import base64
from datetime import timedelta

import pytest

from sell_bot.crypto import SecretCipher
from sell_bot.security.roles import Actor, PermissionDenied, Role
from sell_bot.services.errors import (
    InvalidStateError,
    PlanFeatureError,
    PlanLimitError,
)
from sell_bot.services.orders import OrderService
from sell_bot.services.partner import PartnerService
from sell_bot.services.platform import PlatformService
from tests.test_phase1_services import make_customer, make_shop, make_variant

CIPHER = SecretCipher(base64.b64decode(base64.b64encode(b"k" * 32)))
ADMIN = Actor(1, Role.PLATFORM_ADMIN, None)


async def test_seed_default_plans_idempotent_and_editable(session_factory):
    async with session_factory() as session:
        svc = PlatformService(session, CIPHER)
        plans = await svc.seed_default_plans(ADMIN)
        await session.commit()
        assert [p.name for p in plans] == ["trial", "starter", "pro", "business"]
        assert {p.name: p.price_vnd for p in plans} == {
            "trial": 0,
            "starter": 99000,
            "pro": 249000,
            "business": 599000,
        }
        again = await svc.seed_default_plans(ADMIN)
        assert [p.id for p in again] == [p.id for p in plans]

        starter = plans[1]
        edited = await svc.update_plan(
            ADMIN, starter.id, price_vnd=129000, limit_key="max_products",
            limit_value=150,
        )
        assert edited.price_vnd == 129000 and edited.limits["max_products"] == 150
        edited = await svc.update_plan(
            ADMIN, starter.id, limit_key="feature:partner_api", limit_value=False
        )
        assert edited.limits["features"]["partner_api"] is False
        edited = await svc.update_plan(
            ADMIN, starter.id, limit_key="max_products", limit_value=None
        )
        assert "max_products" not in edited.limits
        off = await svc.update_plan(ADMIN, starter.id, is_active=False)
        assert off.is_active is False
        assert starter.id not in [p.id for p in await svc.list_plans(ADMIN)]
        assert starter.id in [p.id for p in await svc.list_all_plans(ADMIN)]
        with pytest.raises(PermissionDenied):
            await svc.update_plan(
                Actor(9, Role.CUSTOMER, None), starter.id, price_vnd=1
            )
        await session.commit()


async def test_shops_by_plan_expiring_and_detail(session_factory):
    async with session_factory() as session:
        svc = PlatformService(session, CIPHER)
        plans = await svc.seed_default_plans(ADMIN)
        shop, _owner = await make_shop(session, slug="plan-shop", owner_id=100)
        shop.plan_expires_at = None
        await session.flush()
        await svc.assign_plan(ADMIN, shop.id, plans[1].id, 3)
        await session.commit()
        assert [s.id for s in await svc.shops_by_plan(ADMIN, plans[1].id)] == [shop.id]
        assert shop.id in [s.id for s in await svc.expiring_shops(ADMIN, 7)]
        assert shop.id not in [s.id for s in await svc.expiring_shops(ADMIN, 1)]
        detail = await svc.shop_detail(ADMIN, shop.id)
        assert detail["plan"].name == "starter"
        assert detail["bot_username"]
        assert detail["payment_configured"] is True
        # Renewal extends from current expiry.
        before = shop.plan_expires_at
        renewed = await svc.assign_plan(ADMIN, shop.id, plans[2].id, 30)
        assert renewed.plan_expires_at > before + timedelta(days=29)
        await session.commit()


async def test_plan_limits_partner_orders_and_feature(session_factory):
    async with session_factory() as session:
        svc = PlatformService(session, CIPHER)
        plan = await svc.create_plan(
            ADMIN,
            "tiny",
            1000,
            {
                "max_partners": 1,
                "max_orders_per_month": 1,
                "features": {"promo": False},
            },
        )
        shop, owner = await make_shop(session, slug="tiny-shop", owner_id=100)
        await svc.assign_plan(ADMIN, shop.id, plan.id, 30)
        _c, _cat, _p, variant = await make_variant(
            session, shop, owner, price=0, stock=["a|1", "b|2"]
        )
        partners = PartnerService(session, shop.id, CIPHER)
        await partners.create_partner(owner, "p1", "Partner 1")
        with pytest.raises(PlanLimitError):
            await partners.create_partner(owner, "p2", "Partner 2")

        from sell_bot.services.promos import PromoService

        with pytest.raises(PlanFeatureError):
            await PromoService(session, shop.id).create_promo(
                owner, code="X10", kind="percent", value=10
            )

        customer = await make_customer(session, shop.id)
        orders = OrderService(session, shop.id, CIPHER)
        result = await orders.buy_with_wallet(
            customer.id, variant.id, 1, idempotency_key="tiny-1"
        )
        assert result.order.status == "delivered"
        with pytest.raises(PlanLimitError):
            await orders.buy_with_wallet(
                customer.id, variant.id, 1, idempotency_key="tiny-2"
            )
        await session.commit()


async def test_members_customers_and_permissions(session_factory):
    async with session_factory() as session:
        svc = PlatformService(session, CIPHER)
        plan = await svc.create_plan(ADMIN, "staff1", 0, {"max_staff": 2})
        shop, owner = await make_shop(session, slug="member-shop", owner_id=100)
        await svc.assign_plan(ADMIN, shop.id, plan.id, 30)
        await make_customer(session, shop.id, 555)
        await session.commit()

        member = await svc.add_member(owner, shop.id, 200, "staff")
        assert member.role == "staff"
        with pytest.raises(PlanLimitError):
            await svc.add_member(owner, shop.id, 201, "staff")
        # Updating an existing member does not consume a new slot.
        promoted = await svc.add_member(owner, shop.id, 200, "owner")
        assert promoted.role == "owner"
        assert len(await svc.list_members(owner, shop.id)) == 2
        customers = await svc.list_customers(owner, shop.id)
        assert [c.telegram_user_id for c in customers] == [555]

        staff = Actor(200, Role.SHOP_STAFF, shop.id)
        with pytest.raises(PermissionDenied):
            await svc.add_member(staff, shop.id, 300, "staff")
        other_owner = Actor(999, Role.SHOP_OWNER, shop.id + 999)
        with pytest.raises(PermissionDenied):
            await svc.list_customers(other_owner, shop.id)

        await svc.remove_member(owner, shop.id, 200)
        with pytest.raises(InvalidStateError):
            await svc.remove_member(owner, shop.id, 100)  # last owner
        await session.commit()
