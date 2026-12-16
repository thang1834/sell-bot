import pytest
from sqlalchemy import select

from sell_bot.db.models import AuditLog, Customer, PlatformAdmin, Shop, ShopMember
from sell_bot.db.repositories import (
    AuditLogRepository,
    CustomerRepository,
    PlatformRepository,
)
from sell_bot.security.roles import (
    Actor,
    PermissionDenied,
    Role,
    record_admin_action,
    require_role,
    resolve_actor,
)


async def _seed_shops(session_factory):
    async with session_factory() as session:
        shop_a = Shop(name="Shop A", slug="shop-a", status="active")
        shop_b = Shop(name="Shop B", slug="shop-b", status="active")
        session.add_all([shop_a, shop_b])
        await session.flush()
        session.add_all(
            [
                ShopMember(shop_id=shop_a.id, telegram_user_id=10, role="owner"),
                ShopMember(shop_id=shop_b.id, telegram_user_id=20, role="staff"),
                PlatformAdmin(telegram_user_id=99),
            ]
        )
        await session.commit()
        return shop_a.id, shop_b.id


async def test_customer_is_isolated_per_shop(session_factory):
    shop_a, shop_b = await _seed_shops(session_factory)
    async with session_factory() as session:
        customer, created = await CustomerRepository(session, shop_a).get_or_create(
            555, display_name="Khách"
        )
        assert created and not customer.language_chosen
        await CustomerRepository(session, shop_a).set_language(555, "en")
        await session.commit()
        customer_id = customer.id

    async with session_factory() as session:
        # Same Telegram user is a different customer in another shop.
        assert await CustomerRepository(session, shop_b).get_by_telegram_id(555) is None
        # An id from shop A is invisible from shop B.
        assert await CustomerRepository(session, shop_b).get_by_id(customer_id) is None
        found = await CustomerRepository(session, shop_a).get_by_telegram_id(555)
        assert found is not None and found.language == "en" and found.language_chosen


async def test_repository_requires_shop_id(session_factory):
    async with session_factory() as session:
        with pytest.raises(ValueError):
            CustomerRepository(session, 0)


async def test_role_resolution_and_audit(session_factory):
    shop_a, shop_b = await _seed_shops(session_factory)
    async with session_factory() as session:
        assert (await resolve_actor(session, 99, shop_a)).role is Role.PLATFORM_ADMIN
        assert (await resolve_actor(session, 10, shop_a)).role is Role.SHOP_OWNER
        assert (await resolve_actor(session, 20, shop_b)).role is Role.SHOP_STAFF
        # Owner of shop A is only a customer in shop B.
        assert (await resolve_actor(session, 10, shop_b)).role is Role.CUSTOMER
        assert (await resolve_actor(session, 12345, shop_a)).role is Role.CUSTOMER
        # Configured platform admin ids work without a database row.
        actor = await resolve_actor(session, 777, shop_a, frozenset({777}))
        assert actor.role is Role.PLATFORM_ADMIN

        owner = Actor(10, Role.SHOP_OWNER, shop_a)
        await record_admin_action(
            session, owner, "price_changed", target_type="variant", target_id="5"
        )
        await session.commit()
        entries = await AuditLogRepository(session).list_for_shop(shop_a)
        assert len(entries) == 1 and entries[0].action == "price_changed"
        assert await AuditLogRepository(session).list_for_shop(shop_b) == []


async def test_require_role_decorator():
    @require_role(Role.SHOP_OWNER)
    async def admin_only(actor: Actor) -> str:
        return "ok"

    assert await admin_only(Actor(1, Role.PLATFORM_ADMIN)) == "ok"
    with pytest.raises(PermissionDenied):
        await admin_only(Actor(2, Role.CUSTOMER))


async def test_platform_repository_counts_shops(session_factory):
    await _seed_shops(session_factory)
    async with session_factory() as session:
        assert await PlatformRepository(session).count_shops() == 2
        rows = (await session.execute(select(Customer))).scalars().all()
        assert rows == []
        logs = (await session.execute(select(AuditLog))).scalars().all()
        assert logs == []
