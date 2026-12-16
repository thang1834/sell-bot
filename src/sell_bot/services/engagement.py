"""Stock alerts, broadcast and customer blocks (features 30, 31, 33)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.db.models import (
    BroadcastCampaign,
    BroadcastDelivery,
    Customer,
    CustomerBlock,
    StockAlertSubscription,
    Variant,
)
from sell_bot.security.roles import Actor, Role, record_admin_action
from sell_bot.services.common import get_shop, plan_limits, utcnow
from sell_bot.services.errors import InvalidStateError, NotFoundError, PlanLimitError


@dataclass
class BroadcastPlan:
    campaign: BroadcastCampaign
    deliveries: list[BroadcastDelivery] = field(default_factory=list)


class EngagementService:
    def __init__(self, session: AsyncSession, shop_id: int) -> None:
        self._session = session
        self._shop_id = shop_id

    def _require_staff(self, actor: Actor) -> None:
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_STAFF)

    async def _customer(self, customer_id: int) -> Customer:
        customer = await self._session.scalar(
            select(Customer).where(Customer.shop_id == self._shop_id, Customer.id == customer_id)
        )
        if customer is None:
            raise NotFoundError("customer not found")
        return customer

    # -- Stock alerts (30) -----------------------------------------------------

    async def subscribe_stock_alert(
        self, customer_id: int, variant_id: int
    ) -> StockAlertSubscription:
        customer = await self._customer(customer_id)
        if customer.is_blocked:
            raise InvalidStateError("customer is blocked in this shop")
        variant = await self._session.scalar(
            select(Variant).where(Variant.shop_id == self._shop_id, Variant.id == variant_id)
        )
        if variant is None:
            raise NotFoundError("variant not found")
        sub = await self._session.scalar(
            select(StockAlertSubscription).where(
                StockAlertSubscription.shop_id == self._shop_id,
                StockAlertSubscription.customer_id == customer_id,
                StockAlertSubscription.variant_id == variant_id,
            )
        )
        if sub is None:
            sub = StockAlertSubscription(
                shop_id=self._shop_id, customer_id=customer_id, variant_id=variant_id
            )
            self._session.add(sub)
        else:
            sub.status = "active"
            sub.notified_at = None
        await self._session.flush()
        return sub

    async def unsubscribe_stock_alert(self, customer_id: int, variant_id: int) -> bool:
        result = await self._session.execute(
            update(StockAlertSubscription)
            .where(
                StockAlertSubscription.shop_id == self._shop_id,
                StockAlertSubscription.customer_id == customer_id,
                StockAlertSubscription.variant_id == variant_id,
                StockAlertSubscription.status == "active",
            )
            .values(status="cancelled")
        )
        await self._session.flush()
        return bool(result.rowcount)

    async def claim_stock_alert_recipients(self, variant_id: int) -> list[Customer]:
        """Mark active subscriptions notified once per restock and return them.

        Claiming before sending is the anti-spam guard: a second import in
        the same restock wave finds no active subscriptions left.
        """
        subs = list(
            (
                await self._session.execute(
                    select(StockAlertSubscription).where(
                        StockAlertSubscription.shop_id == self._shop_id,
                        StockAlertSubscription.variant_id == variant_id,
                        StockAlertSubscription.status == "active",
                    )
                )
            ).scalars()
        )
        customers: list[Customer] = []
        now = utcnow()
        for sub in subs:
            result = await self._session.execute(
                update(StockAlertSubscription)
                .where(
                    StockAlertSubscription.id == sub.id,
                    StockAlertSubscription.status == "active",
                )
                .values(status="notified", notified_at=now)
            )
            if not result.rowcount:
                continue
            customer = await self._customer(sub.customer_id)
            if not customer.is_blocked:
                customers.append(customer)
        await self._session.flush()
        return customers

    # -- Broadcast (31) ----------------------------------------------------------

    async def set_broadcast_opt_out(self, customer_id: int, opt_out: bool) -> Customer:
        customer = await self._customer(customer_id)
        customer.broadcast_opt_out = opt_out
        await self._session.flush()
        return customer

    async def create_broadcast(self, actor: Actor, content: str) -> BroadcastPlan:
        self._require_staff(actor)
        if not content.strip():
            raise InvalidStateError("broadcast content is required")
        shop = await get_shop(self._session, self._shop_id)
        limits = await plan_limits(self._session, shop)
        monthly_limit = limits.get("max_broadcasts_per_month")
        if monthly_limit is not None:
            since = utcnow() - timedelta(days=30)
            used = await self._session.scalar(
                select(func.count())
                .select_from(BroadcastCampaign)
                .where(
                    BroadcastCampaign.shop_id == self._shop_id,
                    BroadcastCampaign.created_at >= since,
                )
            )
            if int(used or 0) >= int(monthly_limit):
                raise PlanLimitError("max_broadcasts_per_month", int(monthly_limit))
        customers = list(
            (
                await self._session.execute(
                    select(Customer)
                    .where(
                        Customer.shop_id == self._shop_id,
                        Customer.is_blocked.is_(False),
                        Customer.broadcast_opt_out.is_(False),
                    )
                    .order_by(Customer.id)
                )
            ).scalars()
        )
        recipient_limit = limits.get("max_broadcast_recipients")
        if recipient_limit is not None:
            customers = customers[: int(recipient_limit)]
        campaign = BroadcastCampaign(
            shop_id=self._shop_id,
            content=content.strip()[:4000],
            status="queued",
            recipient_count=len(customers),
            created_by_telegram_id=actor.telegram_user_id,
        )
        self._session.add(campaign)
        await self._session.flush()
        deliveries = []
        for customer in customers:
            delivery = BroadcastDelivery(
                shop_id=self._shop_id,
                campaign_id=campaign.id,
                customer_id=customer.id,
                telegram_user_id=customer.telegram_user_id,
            )
            self._session.add(delivery)
            deliveries.append(delivery)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "broadcast_created",
            target_type="broadcast_campaign",
            target_id=str(campaign.id),
            detail={"recipients": len(customers)},
        )
        return BroadcastPlan(campaign=campaign, deliveries=deliveries)

    async def mark_broadcast_result(
        self, delivery_id: int, *, sent: bool, error: str = ""
    ) -> BroadcastCampaign:
        delivery = await self._session.scalar(
            select(BroadcastDelivery).where(
                BroadcastDelivery.shop_id == self._shop_id,
                BroadcastDelivery.id == delivery_id,
            )
        )
        if delivery is None:
            raise NotFoundError("broadcast delivery not found")
        if delivery.status == "queued":
            delivery.status = "sent" if sent else "failed"
            delivery.error = error[:300]
            delivery.sent_at = utcnow() if sent else None
        campaign = await self._session.scalar(
            select(BroadcastCampaign).where(
                BroadcastCampaign.shop_id == self._shop_id,
                BroadcastCampaign.id == delivery.campaign_id,
            )
        )
        counts = dict(
            (
                await self._session.execute(
                    select(BroadcastDelivery.status, func.count())
                    .where(
                        BroadcastDelivery.shop_id == self._shop_id,
                        BroadcastDelivery.campaign_id == campaign.id,
                    )
                    .group_by(BroadcastDelivery.status)
                )
            ).all()
        )
        campaign.sent_count = int(counts.get("sent", 0))
        campaign.failed_count = int(counts.get("failed", 0))
        remaining = int(counts.get("queued", 0))
        campaign.status = "sending" if remaining else "done"
        if not remaining:
            campaign.finished_at = utcnow()
        await self._session.flush()
        return campaign

    async def broadcast_campaigns(self, limit: int = 10) -> list[BroadcastCampaign]:
        result = await self._session.execute(
            select(BroadcastCampaign)
            .where(BroadcastCampaign.shop_id == self._shop_id)
            .order_by(BroadcastCampaign.id.desc())
            .limit(limit)
        )
        return list(result.scalars())

    # -- Customer blocks (33) ------------------------------------------------------

    async def block_customer(
        self, actor: Actor, customer_id: int, *, reason: str = ""
    ) -> CustomerBlock:
        self._require_staff(actor)
        customer = await self._customer(customer_id)
        customer.is_blocked = True
        block = CustomerBlock(
            shop_id=self._shop_id,
            customer_id=customer_id,
            reason=reason.strip()[:300],
            blocked_by_telegram_id=actor.telegram_user_id,
        )
        self._session.add(block)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "customer_blocked",
            target_type="customer",
            target_id=str(customer_id),
            detail={"reason": reason.strip()[:300]},
        )
        return block

    async def unblock_customer(self, actor: Actor, customer_id: int) -> Customer:
        self._require_staff(actor)
        customer = await self._customer(customer_id)
        customer.is_blocked = False
        await self._session.execute(
            update(CustomerBlock)
            .where(
                CustomerBlock.shop_id == self._shop_id,
                CustomerBlock.customer_id == customer_id,
                CustomerBlock.unblocked_at.is_(None),
            )
            .values(unblocked_at=utcnow())
        )
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "customer_unblocked",
            target_type="customer",
            target_id=str(customer_id),
        )
        return customer

    async def blocked_customers(self) -> list[Customer]:
        result = await self._session.execute(
            select(Customer)
            .where(Customer.shop_id == self._shop_id, Customer.is_blocked.is_(True))
            .order_by(Customer.id)
        )
        return list(result.scalars())

    async def find_customer_by_telegram(self, telegram_user_id: int) -> Customer:
        customer = await self._session.scalar(
            select(Customer).where(
                Customer.shop_id == self._shop_id,
                Customer.telegram_user_id == telegram_user_id,
            )
        )
        if customer is None:
            raise NotFoundError("customer not found")
        return customer
