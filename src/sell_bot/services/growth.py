"""Referral, loyalty tiers and flash sales (features 37-39).

Money rules: referral commission is credited only for really paid orders,
once per order, through the wallet ledger. Loyalty discount is computed
from lifetime paid spend in the shop. Flash sale units are claimed with a
conditional update so concurrent buyers cannot oversell the cap.
"""

from __future__ import annotations

import secrets
import string
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.db.models import (
    Customer,
    FlashSale,
    Order,
    ReferralAttribution,
    ReferralCommission,
    ShopGrowthConfig,
    Variant,
)
from sell_bot.security.roles import Actor, Role, record_admin_action
from sell_bot.services.common import aware, get_shop, require_feature, utcnow
from sell_bot.services.errors import InvalidStateError, NotFoundError
from sell_bot.services.wallet import WalletService

PAID_STATUSES = ("paid", "awaiting_delivery", "delivered")


@dataclass
class LoyaltyStatus:
    tier_name: str
    discount_percent: int
    total_spent_vnd: int
    next_tier_name: str | None = None
    next_tier_min_vnd: int | None = None


@dataclass
class FlashQuote:
    sale: FlashSale
    unit_price_vnd: int
    remaining_units: int
    ends_at: datetime


def validate_tiers(tiers: list) -> list[dict]:
    cleaned = []
    seen_min = -1
    for tier in tiers:
        if not isinstance(tier, dict):
            raise InvalidStateError("loyalty tier must be an object")
        name = str(tier.get("name", "")).strip()
        min_spent = int(tier.get("min_spent_vnd", -1))
        percent = int(tier.get("discount_percent", -1))
        if not name or min_spent < 0 or not 0 <= percent <= 100:
            raise InvalidStateError("invalid loyalty tier values")
        if min_spent <= seen_min:
            raise InvalidStateError("loyalty tiers must increase by min_spent_vnd")
        seen_min = min_spent
        cleaned.append({"name": name, "min_spent_vnd": min_spent, "discount_percent": percent})
    return cleaned


class GrowthService:
    def __init__(self, session: AsyncSession, shop_id: int) -> None:
        self._session = session
        self._shop_id = shop_id

    def _require_owner(self, actor: Actor) -> None:
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_OWNER)

    async def config(self) -> ShopGrowthConfig:
        config = await self._session.scalar(
            select(ShopGrowthConfig).where(ShopGrowthConfig.shop_id == self._shop_id)
        )
        if config is None:
            config = ShopGrowthConfig(shop_id=self._shop_id, loyalty_tiers=[])
            self._session.add(config)
            await self._session.flush()
        return config

    async def update_config(self, actor: Actor, **fields) -> ShopGrowthConfig:
        self._require_owner(actor)
        config = await self.config()
        allowed = {
            "referral_enabled",
            "referral_commission_bps",
            "loyalty_tiers",
            "stars_enabled",
            "vnd_per_star",
            "card_enabled",
            "crypto_enabled",
        }
        for key, value in fields.items():
            if key not in allowed:
                raise InvalidStateError(f"unknown growth config field: {key}")
            if key == "loyalty_tiers":
                value = validate_tiers(value)
            if key == "referral_commission_bps" and not 0 <= int(value) <= 10000:
                raise InvalidStateError("referral commission must be 0-10000 bps")
            if key == "vnd_per_star" and int(value) <= 0:
                raise InvalidStateError("vnd_per_star must be positive")
            setattr(config, key, value)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "growth_config_updated",
            target_type="shop",
            target_id=str(self._shop_id),
            detail={"fields": sorted(fields)},
        )
        return config

    # -- Referral (37) -------------------------------------------------------

    async def ensure_referral_code(self, customer_id: int) -> str:
        customer = await self._session.scalar(
            select(Customer).where(Customer.shop_id == self._shop_id, Customer.id == customer_id)
        )
        if customer is None:
            raise NotFoundError("customer not found")
        if customer.referral_code:
            return customer.referral_code
        alphabet = string.ascii_uppercase + string.digits
        for _ in range(10):
            code = "REF" + "".join(secrets.choice(alphabet) for _ in range(8))
            customer.referral_code = code
            try:
                await self._session.flush()
                return code
            except IntegrityError:
                await self._session.rollback()
                customer = await self._session.scalar(
                    select(Customer).where(
                        Customer.shop_id == self._shop_id, Customer.id == customer_id
                    )
                )
        raise InvalidStateError("cannot allocate a referral code")

    async def link_referral(self, customer_id: int, code: str) -> ReferralAttribution:
        """Attach a new customer to a referrer; self/cycle links are refused."""
        config = await self.config()
        if not config.referral_enabled:
            raise InvalidStateError("referral is disabled in this shop")
        code = code.strip().upper()
        referrer = await self._session.scalar(
            select(Customer).where(
                Customer.shop_id == self._shop_id, Customer.referral_code == code
            )
        )
        if referrer is None:
            raise NotFoundError("referral code not found")
        if referrer.id == customer_id:
            raise InvalidStateError("cannot refer yourself")
        existing = await self._session.scalar(
            select(ReferralAttribution).where(
                ReferralAttribution.shop_id == self._shop_id,
                ReferralAttribution.referred_customer_id == customer_id,
            )
        )
        if existing is not None:
            if existing.referrer_customer_id == referrer.id:
                return existing
            raise InvalidStateError("customer already has a referrer")
        # Cycle guard: walking up from the referrer must not reach the customer.
        cursor: int | None = referrer.id
        for _ in range(100):
            if cursor is None:
                break
            if cursor == customer_id:
                raise InvalidStateError("referral cycle is not allowed")
            cursor = await self._session.scalar(
                select(ReferralAttribution.referrer_customer_id).where(
                    ReferralAttribution.shop_id == self._shop_id,
                    ReferralAttribution.referred_customer_id == cursor,
                    ReferralAttribution.status == "active",
                )
            )
        attribution = ReferralAttribution(
            shop_id=self._shop_id,
            referrer_customer_id=referrer.id,
            referred_customer_id=customer_id,
            code_used=code,
            status="active",
        )
        self._session.add(attribution)
        await self._session.flush()
        return attribution

    async def referral_stats(self, customer_id: int) -> dict:
        referred = int(
            await self._session.scalar(
                select(func.count())
                .select_from(ReferralAttribution)
                .where(
                    ReferralAttribution.shop_id == self._shop_id,
                    ReferralAttribution.referrer_customer_id == customer_id,
                    ReferralAttribution.status == "active",
                )
            )
            or 0
        )
        earned = int(
            await self._session.scalar(
                select(func.coalesce(func.sum(ReferralCommission.amount_vnd), 0)).where(
                    ReferralCommission.shop_id == self._shop_id,
                    ReferralCommission.referrer_customer_id == customer_id,
                )
            )
            or 0
        )
        return {"referred_customers": referred, "commission_earned_vnd": earned}

    async def award_commission(self, order: Order) -> ReferralCommission | None:
        """Credit the referrer once for a really paid order (idempotent)."""
        if order.status not in PAID_STATUSES or order.paid_at is None:
            return None
        config = await self.config()
        if not config.referral_enabled or config.referral_commission_bps <= 0:
            return None
        if order.total_vnd <= 0:
            return None
        attribution = await self._session.scalar(
            select(ReferralAttribution).where(
                ReferralAttribution.shop_id == self._shop_id,
                ReferralAttribution.referred_customer_id == order.customer_id,
                ReferralAttribution.status == "active",
            )
        )
        if attribution is None:
            return None
        amount = order.total_vnd * config.referral_commission_bps // 10000
        if amount <= 0:
            return None
        commission = ReferralCommission(
            shop_id=self._shop_id,
            order_id=order.id,
            referrer_customer_id=attribution.referrer_customer_id,
            referred_customer_id=order.customer_id,
            amount_vnd=amount,
            commission_bps=config.referral_commission_bps,
        )
        self._session.add(commission)
        try:
            await self._session.flush()
        except IntegrityError:
            await self._session.rollback()
            return None
        await WalletService(self._session, self._shop_id).credit(
            attribution.referrer_customer_id,
            amount,
            kind="referral_commission",
            idempotency_key=f"referral:order:{order.id}",
            ref_type="order",
            ref_id=str(order.id),
        )
        return commission

    # -- Loyalty (38) --------------------------------------------------------

    async def total_spent(self, customer_id: int) -> int:
        return int(
            await self._session.scalar(
                select(func.coalesce(func.sum(Order.total_vnd), 0)).where(
                    Order.shop_id == self._shop_id,
                    Order.customer_id == customer_id,
                    Order.status.in_(PAID_STATUSES),
                    Order.paid_at.is_not(None),
                )
            )
            or 0
        )

    async def loyalty_status(self, customer_id: int) -> LoyaltyStatus:
        config = await self.config()
        tiers = validate_tiers(list(config.loyalty_tiers or []))
        spent = await self.total_spent(customer_id)
        current = {"name": "", "discount_percent": 0}
        next_tier = None
        for tier in tiers:
            if spent >= tier["min_spent_vnd"]:
                current = tier
            elif next_tier is None:
                next_tier = tier
        return LoyaltyStatus(
            tier_name=current["name"],
            discount_percent=int(current["discount_percent"]),
            total_spent_vnd=spent,
            next_tier_name=next_tier["name"] if next_tier else None,
            next_tier_min_vnd=next_tier["min_spent_vnd"] if next_tier else None,
        )

    async def loyalty_discount(self, customer_id: int, amount_vnd: int) -> int:
        if amount_vnd <= 0:
            return 0
        status = await self.loyalty_status(customer_id)
        return amount_vnd * status.discount_percent // 100

    # -- Flash sale (39) -------------------------------------------------------

    async def create_flash_sale(
        self,
        actor: Actor,
        variant_id: int,
        *,
        sale_price_vnd: int,
        starts_at: datetime,
        ends_at: datetime,
        max_units: int,
    ) -> FlashSale:
        self._require_owner(actor)
        await require_feature(
            self._session, await get_shop(self._session, self._shop_id), "flash_sale"
        )
        variant = await self._session.scalar(
            select(Variant).where(Variant.shop_id == self._shop_id, Variant.id == variant_id)
        )
        if variant is None:
            raise NotFoundError("variant not found")
        if sale_price_vnd < 0 or sale_price_vnd >= variant.price_vnd:
            raise InvalidStateError("sale price must be below the regular price")
        if aware(ends_at) <= aware(starts_at) or max_units <= 0:
            raise InvalidStateError("invalid flash sale window or unit cap")
        overlap = await self._session.scalar(
            select(FlashSale).where(
                FlashSale.shop_id == self._shop_id,
                FlashSale.variant_id == variant_id,
                FlashSale.is_active.is_(True),
                FlashSale.starts_at < aware(ends_at),
                FlashSale.ends_at > aware(starts_at),
            )
        )
        if overlap is not None:
            raise InvalidStateError("another flash sale overlaps this variant")
        sale = FlashSale(
            shop_id=self._shop_id,
            variant_id=variant_id,
            sale_price_vnd=sale_price_vnd,
            starts_at=aware(starts_at),
            ends_at=aware(ends_at),
            max_units=max_units,
            sold_units=0,
            is_active=True,
        )
        self._session.add(sale)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "flash_sale_created",
            target_type="flash_sale",
            target_id=str(sale.id),
        )
        return sale

    async def active_flash_sale(
        self, variant_id: int, *, now: datetime | None = None
    ) -> FlashQuote | None:
        moment = now or utcnow()
        sale = await self._session.scalar(
            select(FlashSale)
            .where(
                FlashSale.shop_id == self._shop_id,
                FlashSale.variant_id == variant_id,
                FlashSale.is_active.is_(True),
                FlashSale.starts_at <= moment,
                FlashSale.ends_at > moment,
                FlashSale.sold_units < FlashSale.max_units,
            )
            .order_by(FlashSale.ends_at)
        )
        if sale is None:
            return None
        return FlashQuote(
            sale=sale,
            unit_price_vnd=sale.sale_price_vnd,
            remaining_units=sale.max_units - sale.sold_units,
            ends_at=aware(sale.ends_at),
        )

    async def list_active_flash_sales(self, *, now: datetime | None = None) -> list[FlashQuote]:
        moment = now or utcnow()
        sales = list(
            (
                await self._session.execute(
                    select(FlashSale)
                    .where(
                        FlashSale.shop_id == self._shop_id,
                        FlashSale.is_active.is_(True),
                        FlashSale.starts_at <= moment,
                        FlashSale.ends_at > moment,
                    )
                    .order_by(FlashSale.ends_at)
                )
            ).scalars()
        )
        return [
            FlashQuote(
                sale=sale,
                unit_price_vnd=sale.sale_price_vnd,
                remaining_units=max(0, sale.max_units - sale.sold_units),
                ends_at=aware(sale.ends_at),
            )
            for sale in sales
        ]

    async def claim_flash_units(self, sale_id: int, qty: int) -> bool:
        """Conditional claim: the cap is never oversold under concurrency."""
        moment = utcnow()
        result = await self._session.execute(
            update(FlashSale)
            .where(
                FlashSale.id == sale_id,
                FlashSale.shop_id == self._shop_id,
                FlashSale.is_active.is_(True),
                FlashSale.starts_at <= moment,
                FlashSale.ends_at > moment,
                FlashSale.sold_units + qty <= FlashSale.max_units,
            )
            .values(sold_units=FlashSale.sold_units + qty)
        )
        await self._session.flush()
        return bool(result.rowcount)

    async def release_flash_units(self, sale_id: int, qty: int) -> None:
        await self._session.execute(
            update(FlashSale)
            .where(
                FlashSale.id == sale_id,
                FlashSale.shop_id == self._shop_id,
                FlashSale.sold_units >= qty,
            )
            .values(sold_units=FlashSale.sold_units - qty)
        )
        await self._session.flush()
