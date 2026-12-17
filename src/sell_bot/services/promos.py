"""Promo codes per shop (feature 29).

Redemption is reserved when the order is created and released if the order
expires or is cancelled, so concurrent checkouts cannot overrun the use
limits: the promo row is locked (PostgreSQL) and ``used_count`` only moves
through conditional updates inside the order transaction.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.db.models import PromoCode, PromoRedemption
from sell_bot.security.roles import Actor, Role, record_admin_action
from sell_bot.services.common import aware, get_shop, require_feature, utcnow
from sell_bot.services.errors import InvalidStateError, NotFoundError


def normalize_code(code: str) -> str:
    return code.strip().upper()


def discount_for(promo: PromoCode, subtotal_vnd: int) -> int:
    if promo.kind == "percent":
        return min(subtotal_vnd, subtotal_vnd * promo.value // 100)
    return min(subtotal_vnd, promo.value)


class PromoService:
    def __init__(self, session: AsyncSession, shop_id: int) -> None:
        self._session = session
        self._shop_id = shop_id

    def _require_owner(self, actor: Actor) -> None:
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_OWNER)

    async def create_promo(
        self,
        actor: Actor,
        *,
        code: str,
        kind: str,
        value: int,
        starts_at: datetime | None = None,
        ends_at: datetime | None = None,
        max_uses: int | None = None,
        max_uses_per_customer: int | None = None,
        variant_ids: list[int] | None = None,
    ) -> PromoCode:
        self._require_owner(actor)
        await require_feature(
            self._session, await get_shop(self._session, self._shop_id), "promo"
        )
        if kind not in ("percent", "fixed"):
            raise InvalidStateError("promo kind must be percent or fixed")
        if value <= 0 or (kind == "percent" and value > 100):
            raise InvalidStateError("invalid promo value")
        if not normalize_code(code):
            raise InvalidStateError("promo code is required")
        promo = PromoCode(
            shop_id=self._shop_id,
            code=normalize_code(code),
            kind=kind,
            value=value,
            starts_at=starts_at,
            ends_at=ends_at,
            max_uses=max_uses,
            max_uses_per_customer=max_uses_per_customer,
            variant_ids=[int(v) for v in (variant_ids or [])],
        )
        self._session.add(promo)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "promo_created",
            target_type="promo_code",
            target_id=str(promo.id),
            detail={"code": promo.code, "kind": kind, "value": value},
        )
        return promo

    async def set_active(self, actor: Actor, promo_id: int, is_active: bool) -> PromoCode:
        self._require_owner(actor)
        promo = await self._session.scalar(
            select(PromoCode).where(PromoCode.shop_id == self._shop_id, PromoCode.id == promo_id)
        )
        if promo is None:
            raise NotFoundError("promo not found")
        promo.is_active = is_active
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "promo_toggled",
            target_type="promo_code",
            target_id=str(promo.id),
            detail={"is_active": is_active},
        )
        return promo

    async def list_promos(self) -> list[PromoCode]:
        result = await self._session.execute(
            select(PromoCode).where(PromoCode.shop_id == self._shop_id).order_by(PromoCode.id)
        )
        return list(result.scalars())

    async def _get_for_update(self, code: str) -> PromoCode:
        stmt = select(PromoCode).where(
            PromoCode.shop_id == self._shop_id, PromoCode.code == normalize_code(code)
        )
        if self._session.bind is not None and self._session.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        promo = await self._session.scalar(stmt)
        if promo is None:
            raise NotFoundError("promo code not found")
        return promo

    def _validate(self, promo: PromoCode, variant_id: int, *, now=None) -> None:
        now = now or utcnow()
        if not promo.is_active:
            raise InvalidStateError("promo code is inactive")
        if promo.starts_at and aware(promo.starts_at) > now:
            raise InvalidStateError("promo code is not active yet")
        if promo.ends_at and aware(promo.ends_at) < now:
            raise InvalidStateError("promo code has expired")
        scope = [int(v) for v in (promo.variant_ids or [])]
        if scope and variant_id not in scope:
            raise InvalidStateError("promo code does not apply to this variant")
        if promo.max_uses is not None and promo.used_count >= promo.max_uses:
            raise InvalidStateError("promo code has no uses left")

    async def quote(
        self, code: str, *, customer_id: int, variant_id: int, subtotal_vnd: int
    ) -> tuple[PromoCode, int]:
        """Validate and price a promo without consuming a use."""
        promo = await self._get_for_update(code)
        self._validate(promo, variant_id)
        await self._check_customer_limit(promo, customer_id)
        return promo, discount_for(promo, subtotal_vnd)

    async def _check_customer_limit(self, promo: PromoCode, customer_id: int) -> None:
        if promo.max_uses_per_customer is None:
            return
        used = await self._session.scalar(
            select(func.count())
            .select_from(PromoRedemption)
            .where(
                PromoRedemption.shop_id == self._shop_id,
                PromoRedemption.promo_code_id == promo.id,
                PromoRedemption.customer_id == customer_id,
                PromoRedemption.status.in_(("reserved", "redeemed")),
            )
        )
        if int(used or 0) >= promo.max_uses_per_customer:
            raise InvalidStateError("promo code already used by this customer")

    async def reserve(
        self,
        code: str,
        *,
        customer_id: int,
        variant_id: int,
        subtotal_vnd: int,
        order_id: int,
    ) -> tuple[PromoCode, int]:
        """Consume one use for an order; caller runs in the order transaction."""
        promo, discount = await self.quote(
            code, customer_id=customer_id, variant_id=variant_id, subtotal_vnd=subtotal_vnd
        )
        conditions = [PromoCode.id == promo.id, PromoCode.shop_id == self._shop_id]
        if promo.max_uses is not None:
            conditions.append(PromoCode.used_count < promo.max_uses)
        result = await self._session.execute(
            update(PromoCode).where(*conditions).values(used_count=PromoCode.used_count + 1)
        )
        if not result.rowcount:
            raise InvalidStateError("promo code has no uses left")
        self._session.add(
            PromoRedemption(
                shop_id=self._shop_id,
                promo_code_id=promo.id,
                customer_id=customer_id,
                order_id=order_id,
                discount_vnd=discount,
                status="reserved",
            )
        )
        await self._session.flush()
        await self._session.refresh(promo)
        return promo, discount

    async def mark_redeemed(self, order_id: int) -> None:
        await self._session.execute(
            update(PromoRedemption)
            .where(
                PromoRedemption.shop_id == self._shop_id,
                PromoRedemption.order_id == order_id,
                PromoRedemption.status == "reserved",
            )
            .values(status="redeemed")
        )
        await self._session.flush()

    async def release_for_order(self, order_id: int) -> bool:
        """Return the use when an unpaid order expires or is cancelled."""
        redemption = await self._session.scalar(
            select(PromoRedemption).where(
                PromoRedemption.shop_id == self._shop_id,
                PromoRedemption.order_id == order_id,
                PromoRedemption.status == "reserved",
            )
        )
        if redemption is None:
            return False
        redemption.status = "released"
        await self._session.execute(
            update(PromoCode)
            .where(
                PromoCode.id == redemption.promo_code_id,
                PromoCode.shop_id == self._shop_id,
                PromoCode.used_count > 0,
            )
            .values(used_count=PromoCode.used_count - 1)
        )
        await self._session.flush()
        return True
