"""Platform administration and shop onboarding (features 9-10).

Plan prices and limits are business-configured data, never hard-coded here.
Bank credentials never enter the platform: onboarding stores only the VietQR
receiving account, the GAS endpoint and its encrypted shared secret.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.crypto import SecretCipher
from sell_bot.db.models import (
    Customer,
    ServicePlan,
    Shop,
    ShopBot,
    ShopMember,
    ShopPaymentConfig,
    ShopSubscription,
)
from sell_bot.payments.adapter import PaymentAdapter, PaymentCheckRequest, PaymentStatus
from sell_bot.security.roles import Actor, Role, record_admin_action
from sell_bot.services.common import get_shop, utcnow
from sell_bot.services.errors import InvalidStateError, NotFoundError
from sell_bot.services.plans import DEFAULT_PLANS

# Returns (telegram_bot_id, username) for a token; injectable for tests.
BotTokenVerifier = Callable[[str], Awaitable[tuple[int, str]]]


async def _default_verify_bot_token(token: str) -> tuple[int, str]:
    from aiogram import Bot

    bot = Bot(token=token)
    try:
        me = await bot.get_me()
        return me.id, me.username or ""
    finally:
        await bot.session.close()


class PlatformService:
    def __init__(self, session: AsyncSession, cipher: SecretCipher) -> None:
        self._session = session
        self._cipher = cipher

    async def create_plan(
        self, actor: Actor, name: str, price_vnd: int, limits: dict
    ) -> ServicePlan:
        actor.require(Role.PLATFORM_ADMIN)
        if price_vnd < 0:
            raise InvalidStateError("plan price cannot be negative")
        plan = ServicePlan(name=name.strip(), price_vnd=price_vnd, limits=limits or {})
        self._session.add(plan)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "plan_created",
            target_type="service_plan",
            target_id=str(plan.id),
            detail={"name": plan.name},
        )
        return plan

    async def list_plans(self, actor: Actor) -> list[ServicePlan]:
        actor.require(Role.PLATFORM_ADMIN)
        result = await self._session.execute(
            select(ServicePlan).where(ServicePlan.is_active.is_(True)).order_by(ServicePlan.id)
        )
        return list(result.scalars())

    async def list_shops(self, actor: Actor) -> list[Shop]:
        actor.require(Role.PLATFORM_ADMIN)
        result = await self._session.execute(select(Shop).order_by(Shop.id))
        return list(result.scalars())

    async def list_all_plans(self, actor: Actor) -> list[ServicePlan]:
        actor.require(Role.PLATFORM_ADMIN)
        result = await self._session.execute(select(ServicePlan).order_by(ServicePlan.id))
        return list(result.scalars())

    async def seed_default_plans(self, actor: Actor) -> list[ServicePlan]:
        """Idempotent: create suggested plans that do not exist yet."""
        actor.require(Role.PLATFORM_ADMIN)
        plans = []
        for name, (price, limits) in DEFAULT_PLANS.items():
            plan = await self._session.scalar(
                select(ServicePlan).where(ServicePlan.name == name)
            )
            if plan is None:
                plan = await self.create_plan(actor, name, price, limits)
            plans.append(plan)
        return plans

    async def update_plan(
        self,
        actor: Actor,
        plan_id: int,
        *,
        price_vnd: int | None = None,
        limit_key: str | None = None,
        limit_value: object = None,
        is_active: bool | None = None,
    ) -> ServicePlan:
        actor.require(Role.PLATFORM_ADMIN)
        plan = await self._session.get(ServicePlan, plan_id)
        if plan is None:
            raise NotFoundError("service plan not found")
        if price_vnd is not None:
            if price_vnd < 0:
                raise InvalidStateError("plan price cannot be negative")
            plan.price_vnd = price_vnd
        if limit_key:
            limits = dict(plan.limits or {})
            if limit_key.startswith("feature:"):
                features = dict(limits.get("features") or {})
                features[limit_key.split(":", 1)[1]] = bool(limit_value)
                limits["features"] = features
            elif limit_value is None:
                limits.pop(limit_key, None)
            else:
                limits[limit_key] = limit_value
            plan.limits = limits
        if is_active is not None:
            plan.is_active = is_active
        await self._session.flush()
        await record_admin_action(
            self._session, actor, "plan_updated", target_type="service_plan",
            target_id=str(plan.id),
            detail={"price_vnd": plan.price_vnd, "is_active": plan.is_active},
        )
        return plan

    async def shops_by_plan(self, actor: Actor, plan_id: int) -> list[Shop]:
        actor.require(Role.PLATFORM_ADMIN)
        result = await self._session.execute(
            select(Shop).where(Shop.plan_id == plan_id).order_by(Shop.id)
        )
        return list(result.scalars())

    async def expiring_shops(self, actor: Actor, within_days: int = 7) -> list[Shop]:
        actor.require(Role.PLATFORM_ADMIN)
        deadline = utcnow() + timedelta(days=max(within_days, 0))
        result = await self._session.execute(
            select(Shop)
            .where(Shop.plan_expires_at.is_not(None), Shop.plan_expires_at <= deadline)
            .order_by(Shop.plan_expires_at)
        )
        return list(result.scalars())

    async def shop_detail(self, actor: Actor, shop_id: int) -> dict:
        """Platform view of one shop: plan, members, counts, config presence."""
        actor.require(Role.PLATFORM_ADMIN)
        shop = await get_shop(self._session, shop_id)
        plan = await self._session.get(ServicePlan, shop.plan_id) if shop.plan_id else None
        members = list(
            (
                await self._session.execute(
                    select(ShopMember)
                    .where(ShopMember.shop_id == shop_id)
                    .order_by(ShopMember.id)
                )
            ).scalars()
        )
        customers = await self._session.scalar(
            select(func.count()).select_from(Customer).where(Customer.shop_id == shop_id)
        )
        bot = await self._session.scalar(
            select(ShopBot).where(ShopBot.shop_id == shop_id)
        )
        payment = await self._session.scalar(
            select(ShopPaymentConfig).where(ShopPaymentConfig.shop_id == shop_id)
        )
        return {
            "shop": shop,
            "plan": plan,
            "members": members,
            "customers": int(customers or 0),
            "bot_username": bot.username if bot else None,
            "payment_configured": bool(payment and payment.is_active),
            "bank_code": payment.bank_code if payment else None,
            "account_no": payment.account_no if payment else None,
        }

    async def list_members(self, actor: Actor, shop_id: int) -> list[ShopMember]:
        self._require_shop_manager(actor, shop_id)
        result = await self._session.execute(
            select(ShopMember).where(ShopMember.shop_id == shop_id).order_by(ShopMember.id)
        )
        return list(result.scalars())

    async def add_member(
        self, actor: Actor, shop_id: int, telegram_user_id: int, role: str = "staff"
    ) -> ShopMember:
        self._require_shop_manager(actor, shop_id)
        if role not in ("owner", "staff"):
            raise InvalidStateError("member role must be owner or staff")
        shop = await get_shop(self._session, shop_id)
        existing = await self._session.scalar(
            select(ShopMember).where(
                ShopMember.shop_id == shop_id,
                ShopMember.telegram_user_id == telegram_user_id,
            )
        )
        if existing is not None:
            existing.role = role
            await self._session.flush()
            return existing
        from sell_bot.services.common import enforce_limit

        await enforce_limit(self._session, shop, "max_staff", ShopMember)
        member = ShopMember(
            shop_id=shop_id, telegram_user_id=telegram_user_id, role=role
        )
        self._session.add(member)
        await self._session.flush()
        await record_admin_action(
            self._session, replace(actor, shop_id=shop_id), "shop_member_added",
            target_type="shop", target_id=str(shop_id),
            detail={"telegram_user_id": telegram_user_id, "role": role},
        )
        return member

    async def remove_member(
        self, actor: Actor, shop_id: int, telegram_user_id: int
    ) -> None:
        self._require_shop_manager(actor, shop_id)
        member = await self._session.scalar(
            select(ShopMember).where(
                ShopMember.shop_id == shop_id,
                ShopMember.telegram_user_id == telegram_user_id,
            )
        )
        if member is None:
            raise NotFoundError("shop member not found")
        owners = await self._session.scalar(
            select(func.count()).select_from(ShopMember).where(
                ShopMember.shop_id == shop_id, ShopMember.role == "owner"
            )
        )
        if member.role == "owner" and int(owners or 0) <= 1:
            raise InvalidStateError("cannot remove the last shop owner")
        await self._session.delete(member)
        await self._session.flush()
        await record_admin_action(
            self._session, replace(actor, shop_id=shop_id), "shop_member_removed",
            target_type="shop", target_id=str(shop_id),
            detail={"telegram_user_id": telegram_user_id},
        )

    async def list_customers(
        self, actor: Actor, shop_id: int, query: str = "", limit: int = 20
    ) -> list[Customer]:
        self._require_shop_manager(actor, shop_id)
        stmt = select(Customer).where(
            Customer.shop_id == shop_id, Customer.telegram_user_id > 0
        )
        if query:
            stmt = stmt.where(
                Customer.display_name.ilike(f"%{query}%")
                | Customer.username.ilike(f"%{query}%")
            )
        result = await self._session.execute(
            stmt.order_by(Customer.id.desc()).limit(max(1, min(limit, 100)))
        )
        return list(result.scalars())

    async def create_shop(
        self,
        actor: Actor,
        *,
        name: str,
        slug: str,
        owner_telegram_id: int,
        plan_id: int | None = None,
        trial_days: int = 14,
    ) -> Shop:
        actor.require(Role.PLATFORM_ADMIN)
        slug = slug.strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,98}", slug):
            raise InvalidStateError("slug must be lowercase letters, digits and dashes")
        now = utcnow()
        shop = Shop(name=name.strip(), slug=slug, status="trial", plan_id=plan_id)
        if plan_id is not None:
            if await self._session.get(ServicePlan, plan_id) is None:
                raise NotFoundError("service plan not found")
            shop.plan_expires_at = now + timedelta(days=max(trial_days, 0))
        self._session.add(shop)
        await self._session.flush()
        self._session.add(
            ShopMember(shop_id=shop.id, telegram_user_id=owner_telegram_id, role="owner")
        )
        if plan_id is not None:
            self._session.add(
                ShopSubscription(
                    shop_id=shop.id,
                    plan_id=plan_id,
                    status="trial",
                    starts_at=now,
                    ends_at=shop.plan_expires_at,
                )
            )
        await self._session.flush()
        await record_admin_action(
            self._session,
            replace(actor, shop_id=shop.id),
            "shop_created",
            target_type="shop",
            target_id=str(shop.id),
            detail={"slug": slug},
        )
        return shop

    async def set_shop_locked(self, actor: Actor, shop_id: int, locked: bool) -> Shop:
        actor.require(Role.PLATFORM_ADMIN)
        shop = await get_shop(self._session, shop_id)
        shop.status = "locked" if locked else ("trial" if shop.plan_expires_at else "active")
        if locked:
            shop.is_open = False
        await self._session.flush()
        await record_admin_action(
            self._session,
            replace(actor, shop_id=shop.id),
            "shop_locked" if locked else "shop_unlocked",
            target_type="shop",
            target_id=str(shop.id),
        )
        return shop

    async def assign_plan(
        self, actor: Actor, shop_id: int, plan_id: int, days: int, *, trial: bool = False
    ) -> Shop:
        """Assign/renew a plan: extends from the later of now and current expiry."""
        actor.require(Role.PLATFORM_ADMIN)
        shop = await get_shop(self._session, shop_id)
        if await self._session.get(ServicePlan, plan_id) is None:
            raise NotFoundError("service plan not found")
        now = utcnow()
        base = shop.plan_expires_at if shop.plan_expires_at and shop.plan_expires_at > now else now
        shop.plan_id = plan_id
        shop.plan_expires_at = base + timedelta(days=days)
        if shop.status != "locked":
            shop.status = "trial" if trial else "active"
        self._session.add(
            ShopSubscription(
                shop_id=shop.id,
                plan_id=plan_id,
                status="trial" if trial else "active",
                starts_at=now,
                ends_at=shop.plan_expires_at,
            )
        )
        await self._session.flush()
        await record_admin_action(
            self._session,
            replace(actor, shop_id=shop.id),
            "shop_plan_assigned",
            target_type="shop",
            target_id=str(shop.id),
            detail={"plan_id": plan_id, "days": days},
        )
        return shop

    # -- Onboarding (feature 10) -------------------------------------------

    def _require_shop_manager(self, actor: Actor, shop_id: int) -> None:
        if actor.role is Role.PLATFORM_ADMIN:
            return
        if actor.role is Role.SHOP_OWNER and actor.shop_id == shop_id:
            return
        actor.require(Role.PLATFORM_ADMIN)  # raises PermissionDenied

    async def attach_bot_token(
        self,
        actor: Actor,
        shop_id: int,
        token: str,
        verifier: BotTokenVerifier | None = None,
    ) -> ShopBot:
        self._require_shop_manager(actor, shop_id)
        await get_shop(self._session, shop_id)
        bot_id, username = await (verifier or _default_verify_bot_token)(token.strip())
        result = await self._session.execute(select(ShopBot).where(ShopBot.shop_id == shop_id))
        shop_bot = result.scalar_one_or_none()
        if shop_bot is None:
            shop_bot = ShopBot(
                shop_id=shop_id, telegram_bot_id=bot_id, username=username, token_encrypted=""
            )
            self._session.add(shop_bot)
        shop_bot.telegram_bot_id = bot_id
        shop_bot.username = username
        shop_bot.token_encrypted = self._cipher.encrypt(token.strip())
        shop_bot.is_active = True
        await self._session.flush()
        await record_admin_action(
            self._session,
            replace(actor, shop_id=shop_id),
            "shop_bot_attached",
            target_type="shop",
            target_id=str(shop_id),
            detail={"username": username},
        )
        return shop_bot

    async def set_payment_config(
        self,
        actor: Actor,
        shop_id: int,
        *,
        bank_code: str,
        account_no: str,
        account_name: str,
        gas_endpoint: str,
        gas_shared_secret: str,
    ) -> ShopPaymentConfig:
        self._require_shop_manager(actor, shop_id)
        await get_shop(self._session, shop_id)
        if not gas_endpoint.startswith("https://"):
            raise InvalidStateError("GAS endpoint must use https")
        result = await self._session.execute(
            select(ShopPaymentConfig).where(ShopPaymentConfig.shop_id == shop_id)
        )
        config = result.scalar_one_or_none()
        if config is None:
            config = ShopPaymentConfig(
                shop_id=shop_id,
                bank_code=bank_code,
                account_no=account_no,
                account_name=account_name,
                gas_endpoint=gas_endpoint,
                gas_secret_encrypted="",
            )
            self._session.add(config)
        config.bank_code = bank_code.strip()
        config.account_no = account_no.strip()
        config.account_name = account_name.strip()
        config.gas_endpoint = gas_endpoint.strip()
        config.gas_secret_encrypted = self._cipher.encrypt(gas_shared_secret)
        config.is_active = True
        await self._session.flush()
        await record_admin_action(
            self._session,
            replace(actor, shop_id=shop_id),
            "shop_payment_config_set",
            target_type="shop",
            target_id=str(shop_id),
            detail={"bank_code": config.bank_code},
        )
        return config

    async def check_gas_connection(
        self, actor: Actor, shop_id: int, adapter: PaymentAdapter
    ) -> bool:
        """Ping the GAS endpoint with a signed probe code that cannot match."""
        self._require_shop_manager(actor, shop_id)
        shop = await get_shop(self._session, shop_id)
        config = await self._payment_config(shop_id)
        if config is None:
            return False
        result = await adapter.check_payment(
            PaymentCheckRequest(
                shop_code=shop.slug,
                payment_code="PING000000",
                amount_vnd=1,
                created_after=utcnow(),
            ),
            endpoint=config.gas_endpoint,
            shared_secret=self._cipher.decrypt(config.gas_secret_encrypted),
        )
        return result.status in (PaymentStatus.NOT_FOUND, PaymentStatus.MATCHED)

    async def _payment_config(self, shop_id: int) -> ShopPaymentConfig | None:
        result = await self._session.execute(
            select(ShopPaymentConfig).where(
                ShopPaymentConfig.shop_id == shop_id,
                ShopPaymentConfig.is_active.is_(True),
            )
        )
        return result.scalar_one_or_none()

    async def onboarding_status(self, shop_id: int) -> dict[str, bool]:
        shop = await get_shop(self._session, shop_id)
        bot = await self._session.scalar(
            select(ShopBot).where(ShopBot.shop_id == shop_id, ShopBot.is_active.is_(True))
        )
        return {
            "bot_attached": bot is not None,
            "payment_configured": await self._payment_config(shop_id) is not None,
            "plan_active": shop.status != "locked",
            "is_open": shop.is_open,
        }

    async def open_shop(self, actor: Actor, shop_id: int) -> Shop:
        self._require_shop_manager(actor, shop_id)
        shop = await get_shop(self._session, shop_id)
        status = await self.onboarding_status(shop_id)
        missing = [
            k for k in ("bot_attached", "payment_configured", "plan_active") if not status[k]
        ]
        if missing:
            raise InvalidStateError(f"shop cannot open yet, missing: {', '.join(missing)}")
        shop.is_open = True
        await self._session.flush()
        await record_admin_action(
            self._session,
            replace(actor, shop_id=shop_id),
            "shop_opened",
            target_type="shop",
            target_id=str(shop_id),
        )
        return shop
