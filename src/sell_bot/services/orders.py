"""Orders, reservations, payment intents, reconciliation, delivery.

Features 15, 16, 18-24. Money and stock move in single transactions:
wallet purchase debits + sells stock atomically; transfer purchase reserves
stock, then reconciliation records the bank transaction once (dedupe) and
fulfils the order in the same transaction.
"""

from __future__ import annotations

import secrets
import string
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import quote

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.crypto import SecretCipher
from sell_bot.db.models import (
    Customer,
    Delivery,
    ManualReconciliationCase,
    Order,
    OrderItem,
    PaymentIntent,
    PaymentTransaction,
    Product,
    Reservation,
    ShopPaymentConfig,
    StarsPayment,
    StockItem,
    Variant,
)
from sell_bot.payments.adapter import PaymentAdapter, PaymentCheckRequest, PaymentStatus
from sell_bot.security.roles import Actor, Role, record_admin_action
from sell_bot.services.catalog import CatalogService, warranty_expiry
from sell_bot.services.common import (
    aware,
    format_money,
    get_shop,
    plan_limits,
    require_shop_can_sell,
    utcnow,
)
from sell_bot.services.errors import (
    InvalidStateError,
    NotFoundError,
    OutOfStockError,
    PlanLimitError,
)
from sell_bot.services.growth import GrowthService
from sell_bot.services.notifications import ShopEvent
from sell_bot.services.promos import PromoService
from sell_bot.services.wallet import WalletService

RESERVATION_TTL_MINUTES = 15
PAYMENT_TTL_MINUTES = 30


@dataclass
class CheckoutResult:
    order: Order
    intent: PaymentIntent | None = None
    deliveries: list[Delivery] = field(default_factory=list)
    contents: list[str] = field(default_factory=list)
    events: list[ShopEvent] = field(default_factory=list)
    already_processed: bool = False


@dataclass
class OrderDetail:
    order: Order
    items: list[OrderItem]
    deliveries: list[Delivery]
    contents: list[str]


def new_payment_code() -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "NAP" + "".join(secrets.choice(alphabet) for _ in range(8))


def vietqr_url(config: ShopPaymentConfig, amount_vnd: int, code: str) -> str:
    return (
        f"https://img.vietqr.io/image/{config.bank_code}-{config.account_no}-compact2.png"
        f"?amount={amount_vnd}&addInfo={quote(code)}&accountName={quote(config.account_name)}"
    )


class OrderService:
    def __init__(
        self,
        session: AsyncSession,
        shop_id: int,
        cipher: SecretCipher,
        *,
        reservation_ttl_minutes: int = RESERVATION_TTL_MINUTES,
        payment_ttl_minutes: int = PAYMENT_TTL_MINUTES,
    ) -> None:
        self._session = session
        self._shop_id = shop_id
        self._cipher = cipher
        self._reservation_ttl = reservation_ttl_minutes
        self._payment_ttl = payment_ttl_minutes
        self._catalog = CatalogService(session, shop_id, cipher)
        self._wallet = WalletService(session, shop_id)
        self._promos = PromoService(session, shop_id)
        self._growth = GrowthService(session, shop_id)

    # -- helpers -------------------------------------------------------------

    async def _customer(self, customer_id: int) -> Customer:
        customer = await self._session.scalar(
            select(Customer).where(Customer.shop_id == self._shop_id, Customer.id == customer_id)
        )
        if customer is None:
            raise NotFoundError("customer not found")
        if customer.is_blocked:
            raise InvalidStateError("customer is blocked in this shop")
        return customer

    async def _variant_product(self, variant_id: int) -> tuple[Variant, Product]:
        variant = await self._catalog.get_variant(variant_id)
        if not variant.is_visible:
            raise NotFoundError("variant not found")
        product = await self._catalog.get_product(variant.product_id)
        return variant, product

    async def _existing_order(self, idempotency_key: str) -> Order | None:
        return await self._session.scalar(
            select(Order).where(
                Order.shop_id == self._shop_id,
                Order.idempotency_key == idempotency_key,
            )
        )

    async def _create_order(
        self,
        customer_id: int,
        variant: Variant,
        product: Product,
        qty: int,
        payment_method: str,
        idempotency_key: str,
        discount_vnd: int = 0,
        promo_code_id: int | None = None,
        unit_price_vnd: int | None = None,
    ) -> Order:
        await self._enforce_monthly_order_limit()
        order = Order(
            shop_id=self._shop_id,
            customer_id=customer_id,
            status="pending_payment",
            total_vnd=max(
                0,
                (variant.price_vnd if unit_price_vnd is None else unit_price_vnd) * qty
                - discount_vnd,
            ),
            discount_vnd=discount_vnd,
            promo_code_id=promo_code_id,
            payment_method=payment_method,
            idempotency_key=idempotency_key,
        )
        self._session.add(order)
        await self._session.flush()
        label = " ".join(part for part in [variant.duration_label, variant.label] if part)
        self._session.add(
            OrderItem(
                shop_id=self._shop_id,
                order_id=order.id,
                variant_id=variant.id,
                product_name=product.name,
                variant_label=label,
                qty=qty,
                unit_price_vnd=variant.price_vnd if unit_price_vnd is None else unit_price_vnd,
            )
        )
        await self._session.flush()
        return order

    async def _enforce_monthly_order_limit(self) -> None:
        shop = await get_shop(self._session, self._shop_id)
        limit = (await plan_limits(self._session, shop)).get("max_orders_per_month")
        if limit is None:
            return
        from sqlalchemy import func

        now = utcnow()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        count = await self._session.scalar(
            select(func.count()).select_from(Order).where(
                Order.shop_id == self._shop_id,
                Order.created_at >= month_start,
                Order.status != "cancelled",
            )
        )
        if int(count or 0) >= int(limit):
            raise PlanLimitError("max_orders_per_month", int(limit))

    def _validate_qty(self, variant: Variant, qty: int) -> None:
        if qty <= 0 or qty > variant.max_qty_per_order:
            raise InvalidStateError(f"quantity must be between 1 and {variant.max_qty_per_order}")

    async def _validate_customer_limit(self, customer_id: int, variant: Variant, qty: int) -> None:
        if not variant.max_qty_per_customer:
            return
        from sqlalchemy import func

        bought = await self._session.scalar(
            select(func.coalesce(func.sum(OrderItem.qty), 0))
            .join(Order, Order.id == OrderItem.order_id)
            .where(
                Order.shop_id == self._shop_id,
                Order.customer_id == customer_id,
                OrderItem.variant_id == variant.id,
                Order.status.in_(("paid", "awaiting_delivery", "delivered")),
            )
        )
        if int(bought or 0) + qty > variant.max_qty_per_customer:
            raise InvalidStateError("purchase limit per customer reached for this variant")

    async def _price_order(
        self, customer_id: int, variant: Variant, qty: int
    ) -> tuple[int, object | None]:
        """Effective unit price; claims flash units when a sale is live."""
        quote = await self._growth.active_flash_sale(variant.id)
        if quote is None:
            return variant.price_vnd, None
        if qty > quote.remaining_units:
            raise InvalidStateError("flash sale units are sold out for this quantity")
        return quote.unit_price_vnd, quote

    async def _apply_discounts(
        self,
        promo_code: str | None,
        customer_id: int,
        variant: Variant,
        qty: int,
        order: Order,
        unit_price_vnd: int,
        flash_quote,
        skip_loyalty: bool = False,
    ) -> None:
        subtotal = unit_price_vnd * qty
        discount = 0
        if promo_code:
            promo, discount = await self._promos.reserve(
                promo_code,
                customer_id=customer_id,
                variant_id=variant.id,
                subtotal_vnd=subtotal,
                order_id=order.id,
            )
            order.promo_code_id = promo.id
        loyalty = (
            0
            if skip_loyalty
            else await self._growth.loyalty_discount(customer_id, max(0, subtotal - discount))
        )
        order.discount_vnd = discount
        order.loyalty_discount_vnd = loyalty
        order.total_vnd = max(0, subtotal - discount - loyalty)
        if flash_quote is not None:
            claimed = await self._growth.claim_flash_units(flash_quote.sale.id, qty)
            if not claimed:
                raise InvalidStateError("flash sale units were just sold out")
            order.flash_sale_id = flash_quote.sale.id
            order.flash_units = qty
            order.flash_claim_status = "claimed"
        await self._session.flush()

    async def _release_flash(self, order: Order) -> None:
        if order.flash_sale_id and order.flash_claim_status == "claimed":
            await self._growth.release_flash_units(order.flash_sale_id, order.flash_units)
            order.flash_claim_status = "released"
            await self._session.flush()

    async def _after_paid(self, order: Order) -> None:
        """Referral commission + public webhook events for a paid order."""
        if order.flash_claim_status == "claimed":
            order.flash_claim_status = "consumed"
        await self._growth.award_commission(order)
        from sell_bot.services.public_api import enqueue_order_event

        await enqueue_order_event(self._session, self._shop_id, "order.paid", order)
        if order.status == "delivered":
            await enqueue_order_event(self._session, self._shop_id, "order.delivered", order)
        await self._session.flush()

    async def _claim_stock(
        self, order: Order, variant: Variant, qty: int, *, reserve: bool
    ) -> list[StockItem]:
        """Claim available items conditionally; the last item goes to one order."""
        await self._catalog.release_expired_reservations()
        stmt = (
            select(StockItem)
            .where(
                StockItem.shop_id == self._shop_id,
                StockItem.variant_id == variant.id,
                StockItem.status == "available",
            )
            .order_by(StockItem.id)
            .limit(qty)
        )
        if self._session.bind is not None and self._session.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update(skip_locked=True)
        items = list((await self._session.execute(stmt)).scalars())
        if len(items) < qty:
            raise OutOfStockError("not enough stock")
        now = utcnow()
        expires = now + timedelta(minutes=self._reservation_ttl)
        claimed: list[StockItem] = []
        for item in items:
            values = (
                {"status": "reserved", "reserved_order_id": order.id, "reserved_until": expires}
                if reserve
                else {"status": "sold", "sold_order_id": order.id, "sold_at": now}
            )
            result = await self._session.execute(
                update(StockItem)
                .where(
                    StockItem.id == item.id,
                    StockItem.shop_id == self._shop_id,
                    StockItem.status == "available",
                )
                .values(**values)
            )
            if not result.rowcount:
                raise OutOfStockError("stock was just taken by another order")
            if reserve:
                self._session.add(
                    Reservation(
                        shop_id=self._shop_id,
                        order_id=order.id,
                        stock_item_id=item.id,
                        status="active",
                        expires_at=expires,
                    )
                )
            claimed.append(item)
        await self._session.flush()
        for item in claimed:
            await self._session.refresh(item)
        return claimed

    async def _deliver_items(
        self, order: Order, variant: Variant, items: list[StockItem]
    ) -> tuple[list[Delivery], list[str]]:
        item_row = await self._session.scalar(
            select(OrderItem).where(
                OrderItem.shop_id == self._shop_id, OrderItem.order_id == order.id
            )
        )
        now = utcnow()
        expiry = warranty_expiry(variant, now)
        if item_row is not None:
            item_row.warranty_expires_at = expiry
        deliveries, contents = [], []
        for stock in items:
            delivery = Delivery(
                shop_id=self._shop_id,
                order_id=order.id,
                order_item_id=item_row.id if item_row else 0,
                stock_item_id=stock.id,
                warranty_expires_at=expiry,
                delivered_at=now,
            )
            self._session.add(delivery)
            deliveries.append(delivery)
            contents.append(self._cipher.decrypt(stock.content_encrypted))
        order.status = "delivered"
        order.delivered_at = now
        await self._session.flush()
        return deliveries, contents

    async def _low_stock_event(self, variant: Variant) -> ShopEvent | None:
        if variant.delivery_kind == "manual":
            return None
        shop = await get_shop(self._session, self._shop_id)
        available = await self._catalog.available_stock(variant.id)
        if available <= shop.low_stock_threshold:
            return ShopEvent(
                kind="low_stock",
                shop_id=self._shop_id,
                params={"variant": variant.id, "available": available},
            )
        return None

    # -- Checkout ------------------------------------------------------------

    async def buy_with_wallet(
        self,
        customer_id: int,
        variant_id: int,
        qty: int,
        *,
        idempotency_key: str,
        promo_code: str | None = None,
        unit_price_override_vnd: int | None = None,
        payment_method: str = "wallet",
        skip_loyalty: bool = False,
        bypass_qty_limits: bool = False,
    ) -> CheckoutResult:
        await require_shop_can_sell(self._session, self._shop_id)
        await self._customer(customer_id)
        existing = await self._existing_order(idempotency_key)
        if existing is not None:
            detail = await self.order_detail(customer_id, existing.id)
            return CheckoutResult(
                order=existing,
                deliveries=detail.deliveries,
                contents=detail.contents,
                already_processed=True,
            )
        variant, product = await self._variant_product(variant_id)
        if bypass_qty_limits:
            if qty <= 0:
                raise InvalidStateError("quantity must be positive")
        else:
            self._validate_qty(variant, qty)
            await self._validate_customer_limit(customer_id, variant, qty)
        unit_price, flash_quote = await self._price_order(customer_id, variant, qty)
        if unit_price_override_vnd is not None:
            # Partner wholesale price; a live flash sale can only lower it,
            # and flash units are still claimed in _apply_discounts.
            unit_price = min(unit_price, unit_price_override_vnd)
        order = await self._create_order(
            customer_id,
            variant,
            product,
            qty,
            payment_method,
            idempotency_key,
            unit_price_vnd=unit_price,
        )
        await self._apply_discounts(
            promo_code,
            customer_id,
            variant,
            qty,
            order,
            unit_price,
            flash_quote,
            skip_loyalty=skip_loyalty,
        )
        if order.total_vnd > 0:
            await self._wallet.debit(
                customer_id,
                order.total_vnd,
                kind="purchase",
                idempotency_key=f"order:{order.id}:wallet",
                ref_type="order",
                ref_id=str(order.id),
            )
        order.paid_at = utcnow()
        await self._promos.mark_redeemed(order.id)
        events = [
            ShopEvent(
                kind="new_order_wallet",
                shop_id=self._shop_id,
                order_id=order.id,
                params={
                    "order": order.id,
                    "product": product.name,
                    "qty": qty,
                    "total": format_money(order.total_vnd),
                },
            )
        ]
        if variant.delivery_kind == "manual":
            order.status = "awaiting_delivery"
            await self._session.flush()
            await self._after_paid(order)
            events.append(
                ShopEvent(
                    kind="awaiting_delivery",
                    shop_id=self._shop_id,
                    order_id=order.id,
                    params={"order": order.id},
                )
            )
            return CheckoutResult(order=order, events=events)
        items = await self._claim_stock(order, variant, qty, reserve=False)
        deliveries, contents = await self._deliver_items(order, variant, items)
        await self._after_paid(order)
        low = await self._low_stock_event(variant)
        if low:
            events.append(low)
        return CheckoutResult(order=order, deliveries=deliveries, contents=contents, events=events)

    async def _create_intent(
        self, customer_id: int, amount_vnd: int, kind: str, order_id: int | None
    ) -> PaymentIntent:
        for _ in range(5):
            intent = PaymentIntent(
                shop_id=self._shop_id,
                customer_id=customer_id,
                order_id=order_id,
                kind=kind,
                code=new_payment_code(),
                amount_vnd=amount_vnd,
                status="pending",
                expires_at=utcnow() + timedelta(minutes=self._payment_ttl),
            )
            self._session.add(intent)
            try:
                await self._session.flush()
                return intent
            except IntegrityError:
                await self._session.rollback()
                continue
        raise InvalidStateError("cannot allocate a unique payment code")

    async def buy_with_transfer(
        self,
        customer_id: int,
        variant_id: int,
        qty: int,
        *,
        idempotency_key: str,
        promo_code: str | None = None,
    ) -> CheckoutResult:
        await require_shop_can_sell(self._session, self._shop_id)
        await self._customer(customer_id)
        existing = await self._existing_order(idempotency_key)
        if existing is not None:
            intent = await self._session.scalar(
                select(PaymentIntent).where(
                    PaymentIntent.shop_id == self._shop_id,
                    PaymentIntent.order_id == existing.id,
                )
            )
            return CheckoutResult(order=existing, intent=intent, already_processed=True)
        variant, product = await self._variant_product(variant_id)
        self._validate_qty(variant, qty)
        await self._validate_customer_limit(customer_id, variant, qty)
        unit_price, flash_quote = await self._price_order(customer_id, variant, qty)
        order = await self._create_order(
            customer_id,
            variant,
            product,
            qty,
            "transfer",
            idempotency_key,
            unit_price_vnd=unit_price,
        )
        await self._apply_discounts(
            promo_code,
            customer_id,
            variant,
            qty,
            order,
            unit_price,
            flash_quote,
        )
        if order.total_vnd <= 0:
            raise InvalidStateError(
                "order total is zero after discount; confirm the free order via wallet"
            )
        if variant.delivery_kind != "manual":
            await self._claim_stock(order, variant, qty, reserve=True)
        intent = await self._create_intent(customer_id, order.total_vnd, "order", order.id)
        return CheckoutResult(order=order, intent=intent)

    async def create_stars_order(
        self,
        customer_id: int,
        variant_id: int,
        qty: int,
        *,
        idempotency_key: str,
        promo_code: str | None = None,
    ) -> CheckoutResult:
        """Reserve stock and price the order in Telegram Stars (43)."""
        await require_shop_can_sell(self._session, self._shop_id)
        await self._customer(customer_id)
        config = await self._growth.config()
        if not config.stars_enabled:
            raise InvalidStateError("Telegram Stars payment is disabled in this shop")
        existing = await self._existing_order(idempotency_key)
        if existing is not None:
            return CheckoutResult(order=existing, already_processed=True)
        variant, product = await self._variant_product(variant_id)
        self._validate_qty(variant, qty)
        await self._validate_customer_limit(customer_id, variant, qty)
        unit_price, flash_quote = await self._price_order(customer_id, variant, qty)
        order = await self._create_order(
            customer_id,
            variant,
            product,
            qty,
            "stars",
            idempotency_key,
            unit_price_vnd=unit_price,
        )
        await self._apply_discounts(
            promo_code,
            customer_id,
            variant,
            qty,
            order,
            unit_price,
            flash_quote,
        )
        if order.total_vnd <= 0:
            raise InvalidStateError("order total is zero; confirm the free order via wallet")
        order.stars_amount = -(-order.total_vnd // config.vnd_per_star)
        if variant.delivery_kind != "manual":
            await self._claim_stock(order, variant, qty, reserve=True)
        await self._session.flush()
        return CheckoutResult(order=order)

    async def fulfil_stars_payment(
        self, order_id: int, customer_id: int, *, telegram_charge_id: str, stars_amount: int
    ) -> CheckoutResult:
        """Record a Stars charge once and deliver through the paid flow."""
        order = await self._order_or_none(order_id)
        if order is None or order.customer_id != customer_id:
            raise NotFoundError("order not found")
        if order.payment_method != "stars":
            raise InvalidStateError("order is not a Stars order")
        if order.stars_amount is not None and stars_amount < order.stars_amount:
            raise InvalidStateError("Stars amount is below the order total")
        payment = StarsPayment(
            shop_id=self._shop_id,
            order_id=order.id,
            customer_id=customer_id,
            telegram_charge_id=telegram_charge_id,
            stars_amount=stars_amount,
            status="paid",
        )
        self._session.add(payment)
        try:
            await self._session.flush()
        except IntegrityError:
            await self._session.rollback()
            detail = await self.order_detail(customer_id, order_id)
            reloaded = await self._order_or_none(order_id)
            return CheckoutResult(
                order=reloaded or order,
                deliveries=detail.deliveries,
                contents=detail.contents,
                already_processed=True,
            )
        if order.status != "pending_payment":
            return CheckoutResult(order=order, already_processed=True)
        return await self._fulfil_paid_order(order)

    async def create_topup_intent(self, customer_id: int, amount_vnd: int) -> PaymentIntent:
        await require_shop_can_sell(self._session, self._shop_id)
        await self._customer(customer_id)
        if amount_vnd <= 0:
            raise InvalidStateError("top-up amount must be positive")
        return await self._create_intent(customer_id, amount_vnd, "topup", None)

    async def payment_config(self) -> ShopPaymentConfig:
        config = await self._session.scalar(
            select(ShopPaymentConfig).where(
                ShopPaymentConfig.shop_id == self._shop_id,
                ShopPaymentConfig.is_active.is_(True),
            )
        )
        if config is None:
            raise InvalidStateError("shop payment is not configured")
        return config

    # -- Reconciliation --------------------------------------------------------

    async def _fulfil_paid_order(self, order: Order) -> CheckoutResult:
        item_row = await self._session.scalar(
            select(OrderItem).where(
                OrderItem.shop_id == self._shop_id, OrderItem.order_id == order.id
            )
        )
        variant = await self._catalog.get_variant(item_row.variant_id)
        order.paid_at = utcnow()
        await self._promos.mark_redeemed(order.id)
        events = [
            ShopEvent(
                kind="new_order_transfer",
                shop_id=self._shop_id,
                order_id=order.id,
                params={
                    "order": order.id,
                    "product": item_row.product_name,
                    "qty": item_row.qty,
                    "total": format_money(order.total_vnd),
                },
            )
        ]
        if variant.delivery_kind == "manual":
            order.status = "awaiting_delivery"
            await self._session.flush()
            await self._after_paid(order)
            events.append(
                ShopEvent(
                    kind="awaiting_delivery",
                    shop_id=self._shop_id,
                    order_id=order.id,
                    params={"order": order.id},
                )
            )
            return CheckoutResult(order=order, events=events)
        reserved = list(
            (
                await self._session.execute(
                    select(StockItem).where(
                        StockItem.shop_id == self._shop_id,
                        StockItem.reserved_order_id == order.id,
                        StockItem.status == "reserved",
                    )
                )
            ).scalars()
        )
        if len(reserved) < item_row.qty:
            # Reservation lapsed before payment matched: manual review, no delivery.
            order.status = "paid"
            await self._session.flush()
            await self._after_paid(order)
            return CheckoutResult(order=order, events=events)
        now = utcnow()
        for stock in reserved:
            await self._session.execute(
                update(StockItem)
                .where(StockItem.id == stock.id, StockItem.status == "reserved")
                .values(
                    status="sold",
                    sold_order_id=order.id,
                    sold_at=now,
                    reserved_order_id=None,
                    reserved_until=None,
                )
            )
            await self._session.refresh(stock)
        await self._session.execute(
            update(Reservation)
            .where(
                Reservation.shop_id == self._shop_id,
                Reservation.order_id == order.id,
                Reservation.status == "active",
            )
            .values(status="consumed")
        )
        deliveries, contents = await self._deliver_items(order, variant, reserved)
        await self._after_paid(order)
        low = await self._low_stock_event(variant)
        if low:
            events.append(low)
        return CheckoutResult(order=order, deliveries=deliveries, contents=contents, events=events)

    async def reconcile_intent(
        self, intent_id: int, adapter: PaymentAdapter
    ) -> CheckoutResult | None:
        """Check one intent via GAS; fulfil exactly once. None = not matched yet."""
        intent = await self._session.scalar(
            select(PaymentIntent).where(
                PaymentIntent.shop_id == self._shop_id, PaymentIntent.id == intent_id
            )
        )
        if intent is None:
            raise NotFoundError("payment intent not found")
        if intent.status == "matched":
            return CheckoutResult(
                order=await self._order_or_none(intent.order_id),
                intent=intent,
                already_processed=True,
            )
        if intent.status != "pending":
            return None
        shop = await get_shop(self._session, self._shop_id)
        config = await self.payment_config()
        result = await adapter.check_payment(
            PaymentCheckRequest(
                shop_code=shop.slug,
                payment_code=intent.code,
                amount_vnd=intent.amount_vnd,
                created_after=aware(intent.created_at),
            ),
            endpoint=config.gas_endpoint,
            shared_secret=self._cipher.decrypt(config.gas_secret_encrypted),
        )
        if result.status is not PaymentStatus.MATCHED or not result.bank_tx_id:
            return None
        if result.amount_vnd is None or result.amount_vnd < intent.amount_vnd:
            intent.status = "manual_review"
            existing_case = await self._session.scalar(
                select(ManualReconciliationCase).where(
                    ManualReconciliationCase.shop_id == self._shop_id,
                    ManualReconciliationCase.bank_tx_id == result.bank_tx_id,
                )
            )
            if existing_case is None:
                self._session.add(
                    ManualReconciliationCase(
                        shop_id=self._shop_id,
                        bank_tx_id=result.bank_tx_id,
                        amount_vnd=result.amount_vnd
                        if result.amount_vnd is not None
                        else intent.amount_vnd,
                        description=result.description,
                        payment_code=intent.code,
                        customer_id=intent.customer_id,
                        payment_intent_id=intent.id,
                        status="open",
                    )
                )
            await self._session.flush()
            return None
        # Dedupe anchor: one bank transaction is recorded once per shop.
        tx = PaymentTransaction(
            shop_id=self._shop_id,
            bank_tx_id=result.bank_tx_id,
            payment_intent_id=intent.id,
            amount_vnd=result.amount_vnd,
            description=result.description,
            transacted_at=result.transacted_at,
        )
        self._session.add(tx)
        try:
            await self._session.flush()
        except IntegrityError:
            await self._session.rollback()
            return CheckoutResult(
                order=await self._order_or_none(intent.order_id),
                intent=intent,
                already_processed=True,
            )
        # Re-read intent state after recording the transaction.
        await self._session.refresh(intent)
        if intent.status != "pending":
            return CheckoutResult(
                order=await self._order_or_none(intent.order_id),
                intent=intent,
                already_processed=True,
            )
        intent.status = "matched"
        intent.matched_at = utcnow()
        await self._session.flush()
        if intent.kind == "topup":
            await self._wallet.credit(
                intent.customer_id,
                intent.amount_vnd,
                kind="topup",
                idempotency_key=f"bank_tx:{result.bank_tx_id}",
                ref_type="payment_intent",
                ref_id=str(intent.id),
            )
            balance = await self._wallet.balance(intent.customer_id)
            return CheckoutResult(
                order=None,
                intent=intent,
                events=[
                    ShopEvent(
                        kind="topup",
                        shop_id=self._shop_id,
                        params={
                            "amount": format_money(intent.amount_vnd),
                            "balance": format_money(balance),
                        },
                    )
                ],
            )
        order = await self._order_or_none(intent.order_id)
        fulfilled = await self._fulfil_paid_order(order)
        fulfilled.intent = intent
        return fulfilled

    async def _order_or_none(self, order_id: int | None) -> Order | None:
        if order_id is None:
            return None
        return await self._session.scalar(
            select(Order).where(Order.shop_id == self._shop_id, Order.id == order_id)
        )

    async def apply_manual_payment(
        self, intent: PaymentIntent, *, bank_tx_id: str, amount_vnd: int, description: str = ""
    ) -> CheckoutResult:
        """Fulfil an intent from a manually verified bank transaction (34).

        The bank transaction row is the dedupe anchor, exactly like the
        automatic GAS path; a second attempt returns already_processed.
        """
        if intent.status == "matched":
            return CheckoutResult(
                order=await self._order_or_none(intent.order_id),
                intent=intent,
                already_processed=True,
            )
        tx = PaymentTransaction(
            shop_id=self._shop_id,
            bank_tx_id=bank_tx_id,
            payment_intent_id=intent.id,
            amount_vnd=amount_vnd,
            description=description,
        )
        self._session.add(tx)
        try:
            await self._session.flush()
        except IntegrityError:
            await self._session.rollback()
            return CheckoutResult(
                order=await self._order_or_none(intent.order_id),
                intent=intent,
                already_processed=True,
            )
        intent.status = "matched"
        intent.matched_at = utcnow()
        await self._session.flush()
        if intent.kind == "topup":
            await self._wallet.credit(
                intent.customer_id,
                amount_vnd,
                kind="topup_manual",
                idempotency_key=f"bank_tx:{bank_tx_id}",
                ref_type="payment_intent",
                ref_id=str(intent.id),
            )
            return CheckoutResult(order=None, intent=intent)
        order = await self._order_or_none(intent.order_id)
        fulfilled = await self._fulfil_paid_order(order)
        fulfilled.intent = intent
        return fulfilled

    async def pending_intents(self, limit: int = 50) -> list[PaymentIntent]:
        result = await self._session.execute(
            select(PaymentIntent)
            .where(PaymentIntent.shop_id == self._shop_id, PaymentIntent.status == "pending")
            .order_by(PaymentIntent.id)
            .limit(limit)
        )
        return list(result.scalars())

    async def expire_stale(self) -> dict[str, int]:
        """Expire overdue intents/orders and release their reservations."""
        now = utcnow()
        released = await self._catalog.release_expired_reservations()
        intents = list(
            (
                await self._session.execute(
                    select(PaymentIntent).where(
                        PaymentIntent.shop_id == self._shop_id,
                        PaymentIntent.status == "pending",
                        PaymentIntent.expires_at < now,
                    )
                )
            ).scalars()
        )
        expired_orders = 0
        for intent in intents:
            intent.status = "expired"
            if intent.order_id:
                order = await self._order_or_none(intent.order_id)
                if order is not None and order.status == "pending_payment":
                    order.status = "expired"
                    expired_orders += 1
                    await self._promos.release_for_order(order.id)
                    await self._release_flash(order)
        await self._session.flush()
        return {
            "released_stock": released,
            "expired_intents": len(intents),
            "expired_orders": expired_orders,
        }

    async def cancel_pending_order(self, customer_id: int, order_id: int) -> Order:
        order = await self._order_or_none(order_id)
        if order is None or order.customer_id != customer_id:
            raise NotFoundError("order not found")
        if order.status != "pending_payment":
            raise InvalidStateError("only pending orders can be cancelled")
        order.status = "cancelled"
        await self._promos.release_for_order(order.id)
        await self._release_flash(order)
        await self._session.execute(
            update(StockItem)
            .where(
                StockItem.shop_id == self._shop_id,
                StockItem.reserved_order_id == order.id,
                StockItem.status == "reserved",
            )
            .values(status="available", reserved_order_id=None, reserved_until=None)
        )
        await self._session.execute(
            update(Reservation)
            .where(
                Reservation.shop_id == self._shop_id,
                Reservation.order_id == order.id,
                Reservation.status == "active",
            )
            .values(status="released")
        )
        await self._session.execute(
            update(PaymentIntent)
            .where(
                PaymentIntent.shop_id == self._shop_id,
                PaymentIntent.order_id == order.id,
                PaymentIntent.status == "pending",
            )
            .values(status="cancelled")
        )
        await self._session.flush()
        return order

    # -- Manual delivery & order history ---------------------------------------

    async def awaiting_delivery_orders(self) -> list[Order]:
        result = await self._session.execute(
            select(Order)
            .where(Order.shop_id == self._shop_id, Order.status == "awaiting_delivery")
            .order_by(Order.id)
        )
        return list(result.scalars())

    async def deliver_manually(
        self, actor: Actor, order_id: int, contents: list[str]
    ) -> CheckoutResult:
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_STAFF)
        order = await self._order_or_none(order_id)
        if order is None:
            raise NotFoundError("order not found")
        if order.status != "awaiting_delivery":
            raise InvalidStateError("order is not awaiting manual delivery")
        item_row = await self._session.scalar(
            select(OrderItem).where(
                OrderItem.shop_id == self._shop_id, OrderItem.order_id == order.id
            )
        )
        cleaned = [line.strip() for line in contents if line.strip()]
        if len(cleaned) != item_row.qty:
            raise InvalidStateError(f"need exactly {item_row.qty} delivered item(s)")
        variant = await self._catalog.get_variant(item_row.variant_id)
        now = utcnow()
        expiry = warranty_expiry(variant, now)
        item_row.warranty_expires_at = expiry
        deliveries = []
        for line in cleaned:
            delivery = Delivery(
                shop_id=self._shop_id,
                order_id=order.id,
                order_item_id=item_row.id,
                stock_item_id=None,
                content_encrypted=self._cipher.encrypt(line),
                warranty_expires_at=expiry,
                delivered_at=now,
            )
            self._session.add(delivery)
            deliveries.append(delivery)
        order.status = "delivered"
        order.delivered_at = now
        await self._session.flush()
        from sell_bot.services.public_api import enqueue_order_event

        await enqueue_order_event(self._session, self._shop_id, "order.delivered", order)
        await record_admin_action(
            self._session,
            actor,
            "manual_delivery",
            target_type="order",
            target_id=str(order.id),
        )
        return CheckoutResult(order=order, deliveries=deliveries, contents=cleaned)

    async def my_orders(
        self, customer_id: int, *, page: int = 1, page_size: int = 8
    ) -> tuple[list[Order], int]:
        from sqlalchemy import func

        total = await self._session.scalar(
            select(func.count())
            .select_from(Order)
            .where(Order.shop_id == self._shop_id, Order.customer_id == customer_id)
        )
        result = await self._session.execute(
            select(Order)
            .where(Order.shop_id == self._shop_id, Order.customer_id == customer_id)
            .order_by(Order.id.desc())
            .offset(max(page - 1, 0) * page_size)
            .limit(page_size)
        )
        return list(result.scalars()), int(total or 0)

    async def order_detail(self, customer_id: int, order_id: int) -> OrderDetail:
        order = await self._order_or_none(order_id)
        if order is None or order.customer_id != customer_id:
            raise NotFoundError("order not found")
        items = list(
            (
                await self._session.execute(
                    select(OrderItem).where(
                        OrderItem.shop_id == self._shop_id, OrderItem.order_id == order.id
                    )
                )
            ).scalars()
        )
        deliveries = list(
            (
                await self._session.execute(
                    select(Delivery)
                    .where(Delivery.shop_id == self._shop_id, Delivery.order_id == order.id)
                    .order_by(Delivery.id)
                )
            ).scalars()
        )
        contents: list[str] = []
        for delivery in deliveries:
            if delivery.content_encrypted:
                contents.append(self._cipher.decrypt(delivery.content_encrypted))
            elif delivery.stock_item_id:
                stock = await self._session.scalar(
                    select(StockItem).where(
                        StockItem.shop_id == self._shop_id,
                        StockItem.id == delivery.stock_item_id,
                    )
                )
                if stock is not None:
                    contents.append(self._cipher.decrypt(stock.content_encrypted))
        return OrderDetail(order=order, items=items, deliveries=deliveries, contents=contents)
