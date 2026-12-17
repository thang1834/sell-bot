"""Warranty tickets, replacement and pro-rata refunds (features 27-28).

History is never rewritten: replacement creates a new delivery, refunds are
new ledger entries, and the original order/delivery rows stay as evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.crypto import SecretCipher
from sell_bot.db.models import (
    Customer,
    Delivery,
    Order,
    OrderItem,
    StockItem,
    Variant,
    WarrantyTicket,
)
from sell_bot.security.roles import Actor, Role, record_admin_action
from sell_bot.services.catalog import CatalogService, warranty_expiry
from sell_bot.services.common import aware, format_money, utcnow
from sell_bot.services.errors import InvalidStateError, NotFoundError, OutOfStockError
from sell_bot.services.notifications import ShopEvent
from sell_bot.services.wallet import WalletService


@dataclass
class TicketResult:
    ticket: WarrantyTicket
    contents: list[str] = field(default_factory=list)
    customer_telegram_id: int | None = None
    customer_language: str = "vi"
    events: list[ShopEvent] = field(default_factory=list)


def refund_amount(variant: Variant, unit_price_vnd: int, delivery: Delivery, *, now=None) -> int:
    """BH24H refunds in full; BHF/custom refund the unused time share."""
    now = now or utcnow()
    if variant.warranty_kind == "none":
        return 0
    if variant.warranty_kind == "h24":
        return unit_price_vnd
    total_days = variant.duration_days if variant.warranty_kind == "full" else variant.warranty_days
    expiry = aware(delivery.warranty_expires_at)
    if not total_days or expiry is None:
        return unit_price_vnd
    remaining_seconds = max(0.0, (expiry - now).total_seconds())
    total_seconds = total_days * 86400
    return min(unit_price_vnd, int(unit_price_vnd * remaining_seconds / total_seconds))


class WarrantyService:
    def __init__(self, session: AsyncSession, shop_id: int, cipher: SecretCipher) -> None:
        self._session = session
        self._shop_id = shop_id
        self._cipher = cipher
        self._catalog = CatalogService(session, shop_id, cipher)
        self._wallet = WalletService(session, shop_id)

    def _require_staff(self, actor: Actor) -> None:
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_STAFF)

    async def _delivery_context(self, delivery_id: int):
        delivery = await self._session.scalar(
            select(Delivery).where(Delivery.shop_id == self._shop_id, Delivery.id == delivery_id)
        )
        if delivery is None:
            raise NotFoundError("delivery not found")
        order = await self._session.scalar(
            select(Order).where(Order.shop_id == self._shop_id, Order.id == delivery.order_id)
        )
        item = await self._session.scalar(
            select(OrderItem).where(
                OrderItem.shop_id == self._shop_id, OrderItem.id == delivery.order_item_id
            )
        )
        variant = await self._catalog.get_variant(item.variant_id) if item else None
        return delivery, order, item, variant

    async def create_ticket(self, customer_id: int, delivery_id: int, reason: str) -> TicketResult:
        customer = await self._session.scalar(
            select(Customer).where(Customer.shop_id == self._shop_id, Customer.id == customer_id)
        )
        if customer is None:
            raise NotFoundError("customer not found")
        if customer.is_blocked:
            raise InvalidStateError("customer is blocked in this shop")
        delivery, order, _item, variant = await self._delivery_context(delivery_id)
        if order is None or order.customer_id != customer_id:
            raise NotFoundError("delivery not found")
        if delivery.status != "delivered":
            raise InvalidStateError("this item was already replaced or refunded")
        if variant is None or variant.warranty_kind == "none":
            raise InvalidStateError("KBH: this variant has no warranty")
        expiry = aware(delivery.warranty_expires_at)
        if expiry is not None and expiry < utcnow():
            raise InvalidStateError("warranty period has expired")
        open_ticket = await self._session.scalar(
            select(WarrantyTicket).where(
                WarrantyTicket.shop_id == self._shop_id,
                WarrantyTicket.delivery_id == delivery_id,
                WarrantyTicket.status == "open",
            )
        )
        if open_ticket is not None:
            raise InvalidStateError("an open ticket already exists for this item")
        if not reason.strip():
            raise InvalidStateError("please describe the problem")
        ticket = WarrantyTicket(
            shop_id=self._shop_id,
            customer_id=customer_id,
            order_id=order.id,
            delivery_id=delivery_id,
            status="open",
            reason=reason.strip()[:2000],
        )
        self._session.add(ticket)
        await self._session.flush()
        return TicketResult(
            ticket=ticket,
            customer_telegram_id=customer.telegram_user_id,
            customer_language=customer.language,
            events=[
                ShopEvent(
                    kind="warranty_ticket",
                    shop_id=self._shop_id,
                    order_id=order.id,
                    params={
                        "ticket": ticket.id,
                        "order": order.id,
                        "reason": reason.strip()[:160],
                    },
                )
            ],
        )

    async def my_tickets(self, customer_id: int, limit: int = 20) -> list[WarrantyTicket]:
        result = await self._session.execute(
            select(WarrantyTicket)
            .where(
                WarrantyTicket.shop_id == self._shop_id,
                WarrantyTicket.customer_id == customer_id,
            )
            .order_by(WarrantyTicket.id.desc())
            .limit(limit)
        )
        return list(result.scalars())

    async def open_tickets(self, limit: int = 50) -> list[WarrantyTicket]:
        result = await self._session.execute(
            select(WarrantyTicket)
            .where(WarrantyTicket.shop_id == self._shop_id, WarrantyTicket.status == "open")
            .order_by(WarrantyTicket.id)
            .limit(limit)
        )
        return list(result.scalars())

    async def _open_ticket(self, ticket_id: int) -> WarrantyTicket:
        ticket = await self._session.scalar(
            select(WarrantyTicket).where(
                WarrantyTicket.shop_id == self._shop_id, WarrantyTicket.id == ticket_id
            )
        )
        if ticket is None:
            raise NotFoundError("ticket not found")
        if ticket.status != "open":
            raise InvalidStateError("ticket is already resolved")
        return ticket

    async def _customer_of(self, ticket: WarrantyTicket) -> Customer | None:
        return await self._session.scalar(
            select(Customer).where(
                Customer.shop_id == self._shop_id, Customer.id == ticket.customer_id
            )
        )

    def _finish(self, ticket, actor, status, resolution):
        ticket.status = status
        ticket.resolution = resolution.strip()[:2000]
        ticket.resolved_at = utcnow()
        ticket.resolved_by_telegram_id = actor.telegram_user_id

    async def replace(
        self,
        actor: Actor,
        ticket_id: int,
        *,
        replacement_content: str | None = None,
        resolution: str = "",
    ) -> TicketResult:
        self._require_staff(actor)
        ticket = await self._open_ticket(ticket_id)
        delivery, order, item, variant = await self._delivery_context(ticket.delivery_id)
        now = utcnow()
        # BHF keeps the original expiry; other kinds restart their window.
        if variant.warranty_kind == "full":
            expiry = delivery.warranty_expires_at
        else:
            expiry = warranty_expiry(variant, now)
        contents: list[str] = []
        stock_item_id = None
        content_encrypted = None
        if variant.delivery_kind == "manual":
            if not (replacement_content or "").strip():
                raise InvalidStateError("manual replacement content is required")
            content_encrypted = self._cipher.encrypt(replacement_content.strip())
            contents = [replacement_content.strip()]
        else:
            stmt = (
                select(StockItem)
                .where(
                    StockItem.shop_id == self._shop_id,
                    StockItem.variant_id == variant.id,
                    StockItem.status == "available",
                )
                .order_by(StockItem.id)
                .limit(1)
            )
            if self._session.bind is not None and self._session.bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update(skip_locked=True)
            stock = await self._session.scalar(stmt)
            if stock is None:
                raise OutOfStockError("no replacement stock; refund instead")
            result = await self._session.execute(
                update(StockItem)
                .where(
                    StockItem.id == stock.id,
                    StockItem.shop_id == self._shop_id,
                    StockItem.status == "available",
                )
                .values(status="sold", sold_order_id=order.id, sold_at=now)
            )
            if not result.rowcount:
                raise OutOfStockError("replacement stock was just taken")
            stock_item_id = stock.id
            contents = [self._cipher.decrypt(stock.content_encrypted)]
        new_delivery = Delivery(
            shop_id=self._shop_id,
            order_id=order.id,
            order_item_id=item.id,
            stock_item_id=stock_item_id,
            content_encrypted=content_encrypted,
            warranty_expires_at=expiry,
            delivered_at=now,
            status="delivered",
        )
        self._session.add(new_delivery)
        await self._session.flush()
        delivery.status = "replaced"
        delivery.replaced_by_delivery_id = new_delivery.id
        ticket.replacement_delivery_id = new_delivery.id
        self._finish(ticket, actor, "replaced", resolution)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "warranty_replaced",
            target_type="warranty_ticket",
            target_id=str(ticket.id),
        )
        customer = await self._customer_of(ticket)
        return TicketResult(
            ticket=ticket,
            contents=contents,
            customer_telegram_id=customer.telegram_user_id if customer else None,
            customer_language=customer.language if customer else "vi",
        )

    async def refund(self, actor: Actor, ticket_id: int, *, resolution: str = "") -> TicketResult:
        self._require_staff(actor)
        ticket = await self._open_ticket(ticket_id)
        delivery, _order, item, variant = await self._delivery_context(ticket.delivery_id)
        if variant.warranty_kind == "none":
            raise InvalidStateError("KBH: this variant has no warranty")
        amount = refund_amount(variant, item.unit_price_vnd, delivery)
        ticket.refund_vnd = amount
        if amount > 0:
            await self._wallet.credit(
                ticket.customer_id,
                amount,
                kind="warranty_refund",
                idempotency_key=f"ticket:{ticket.id}:refund",
                ref_type="warranty_ticket",
                ref_id=str(ticket.id),
                note=resolution.strip()[:300],
            )
        delivery.status = "refunded"
        self._finish(
            ticket, actor, "refunded", f"{resolution.strip()} ({format_money(amount)})".strip()
        )
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "warranty_refunded",
            target_type="warranty_ticket",
            target_id=str(ticket.id),
            detail={"refund_vnd": amount},
        )
        customer = await self._customer_of(ticket)
        return TicketResult(
            ticket=ticket,
            customer_telegram_id=customer.telegram_user_id if customer else None,
            customer_language=customer.language if customer else "vi",
        )

    async def reject(self, actor: Actor, ticket_id: int, *, reason: str) -> TicketResult:
        self._require_staff(actor)
        if not reason.strip():
            raise InvalidStateError("rejection reason is required")
        ticket = await self._open_ticket(ticket_id)
        self._finish(ticket, actor, "rejected", reason)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "warranty_rejected",
            target_type="warranty_ticket",
            target_id=str(ticket.id),
            detail={"reason": reason.strip()[:300]},
        )
        customer = await self._customer_of(ticket)
        return TicketResult(
            ticket=ticket,
            customer_telegram_id=customer.telegram_user_id if customer else None,
            customer_language=customer.language if customer else "vi",
        )


__all__ = ["TicketResult", "WarrantyService", "refund_amount"]
