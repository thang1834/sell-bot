"""Shop-scoped repositories.

Business repositories are constructed with a ``shop_id`` and filter every
query by it, so an id from another shop behaves as if it does not exist.
Platform-level repositories are named explicitly and used only by platform
administration code paths.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.db.models import (
    AuditLog,
    Customer,
    PlatformAdmin,
    Shop,
    ShopBot,
    ShopMember,
    ShopPaymentConfig,
)


def _require_shop_id(shop_id: int) -> int:
    if not isinstance(shop_id, int) or shop_id <= 0:
        raise ValueError("a positive shop_id is required for shop-scoped queries")
    return shop_id


class CustomerRepository:
    def __init__(self, session: AsyncSession, shop_id: int) -> None:
        self._session = session
        self._shop_id = _require_shop_id(shop_id)

    async def get_by_telegram_id(self, telegram_user_id: int) -> Customer | None:
        result = await self._session.execute(
            select(Customer).where(
                Customer.shop_id == self._shop_id,
                Customer.telegram_user_id == telegram_user_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, customer_id: int) -> Customer | None:
        result = await self._session.execute(
            select(Customer).where(Customer.shop_id == self._shop_id, Customer.id == customer_id)
        )
        return result.scalar_one_or_none()

    async def get_or_create(
        self,
        telegram_user_id: int,
        display_name: str = "",
        username: str | None = None,
        default_language: str = "vi",
    ) -> tuple[Customer, bool]:
        customer = await self.get_by_telegram_id(telegram_user_id)
        if customer is not None:
            if display_name and customer.display_name != display_name:
                customer.display_name = display_name
            if username is not None:
                customer.username = username
            return customer, False
        customer = Customer(
            shop_id=self._shop_id,
            telegram_user_id=telegram_user_id,
            display_name=display_name,
            username=username,
            language=default_language,
            language_chosen=False,
        )
        self._session.add(customer)
        await self._session.flush()
        return customer, True

    async def set_language(self, telegram_user_id: int, language: str) -> Customer | None:
        if language not in {"vi", "en"}:
            raise ValueError("language must be 'vi' or 'en'")
        customer = await self.get_by_telegram_id(telegram_user_id)
        if customer is None:
            return None
        customer.language = language
        customer.language_chosen = True
        await self._session.flush()
        return customer


class ShopMemberRepository:
    def __init__(self, session: AsyncSession, shop_id: int) -> None:
        self._session = session
        self._shop_id = _require_shop_id(shop_id)

    async def get_by_telegram_id(self, telegram_user_id: int) -> ShopMember | None:
        result = await self._session.execute(
            select(ShopMember).where(
                ShopMember.shop_id == self._shop_id,
                ShopMember.telegram_user_id == telegram_user_id,
            )
        )
        return result.scalar_one_or_none()


class ShopPaymentConfigRepository:
    def __init__(self, session: AsyncSession, shop_id: int) -> None:
        self._session = session
        self._shop_id = _require_shop_id(shop_id)

    async def get_active(self) -> ShopPaymentConfig | None:
        result = await self._session.execute(
            select(ShopPaymentConfig).where(
                ShopPaymentConfig.shop_id == self._shop_id,
                ShopPaymentConfig.is_active.is_(True),
            )
        )
        return result.scalar_one_or_none()


class AuditLogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def append(
        self,
        *,
        actor_telegram_id: int,
        actor_role: str,
        action: str,
        shop_id: int | None = None,
        target_type: str = "",
        target_id: str = "",
        detail: dict | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            shop_id=shop_id,
            actor_telegram_id=actor_telegram_id,
            actor_role=actor_role,
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=detail or {},
        )
        self._session.add(entry)
        await self._session.flush()
        return entry

    async def list_for_shop(self, shop_id: int, limit: int = 50) -> list[AuditLog]:
        _require_shop_id(shop_id)
        result = await self._session.execute(
            select(AuditLog)
            .where(AuditLog.shop_id == shop_id)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(limit)
        )
        return list(result.scalars())


class PlatformRepository:
    """Cross-shop reads for platform administration and bot startup only."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_active_shop_bots(self) -> list[ShopBot]:
        result = await self._session.execute(
            select(ShopBot)
            .join(Shop, Shop.id == ShopBot.shop_id)
            .where(ShopBot.is_active.is_(True), Shop.status != "locked")
            .order_by(ShopBot.shop_id)
        )
        return list(result.scalars())

    async def get_shop(self, shop_id: int) -> Shop | None:
        return await self._session.get(Shop, shop_id)

    async def count_shops(self) -> int:
        result = await self._session.execute(select(func.count()).select_from(Shop))
        return int(result.scalar_one())

    async def is_platform_admin(self, telegram_user_id: int) -> bool:
        result = await self._session.execute(
            select(PlatformAdmin).where(
                PlatformAdmin.telegram_user_id == telegram_user_id,
                PlatformAdmin.is_active.is_(True),
            )
        )
        return result.scalar_one_or_none() is not None
