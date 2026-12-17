"""Wholesale partner accounts, keys, tiers and partner ordering.

A partner is a wholesale customer of one shop. Its balance lives in the
existing wallet/ledger (linked synthetic Customer), orders reuse
OrderService so stock claiming, delivery, flash-sale claiming and
idempotency cannot diverge from retail checkout. Wholesale tiers only
change the unit price; a live flash sale can lower it further.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.crypto import SecretCipher
from sell_bot.db.models import (
    Category,
    Customer,
    Delivery,
    Order,
    OrderItem,
    Partner,
    PartnerApiKey,
    Product,
    StockItem,
    Variant,
    WholesaleTier,
)
from sell_bot.security.roles import Actor, Role, record_admin_action
from sell_bot.services.common import aware, enforce_limit, get_shop, require_feature, utcnow
from sell_bot.services.errors import (
    InsufficientBalanceError,
    InvalidStateError,
    NotFoundError,
    OutOfStockError,
)
from sell_bot.services.orders import CheckoutResult, OrderService
from sell_bot.services.public_api import hash_api_key
from sell_bot.services.wallet import WalletService

PARTNER_SCOPES = ("partner",)


class PartnerSuspendedError(InvalidStateError):
    code = "partner_suspended"


class PartnerValidationError(InvalidStateError):
    code = "validation_error"


@dataclass
class PartnerAuth:
    partner: Partner
    key: PartnerApiKey


class PartnerService:
    def __init__(self, session: AsyncSession, shop_id: int, cipher: SecretCipher) -> None:
        self._session = session
        self._shop_id = shop_id
        self._cipher = cipher
        self._wallet = WalletService(session, shop_id)

    def _require_owner(self, actor: Actor) -> None:
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_OWNER)

    async def _partner(self, partner_id: int) -> Partner:
        partner = await self._session.scalar(
            select(Partner).where(Partner.shop_id == self._shop_id, Partner.id == partner_id)
        )
        if partner is None:
            raise NotFoundError("partner not found")
        return partner

    # -- admin -------------------------------------------------------------

    async def create_partner(self, actor: Actor, code: str, name: str) -> Partner:
        self._require_owner(actor)
        shop = await get_shop(self._session, self._shop_id)
        await require_feature(self._session, shop, "partner_api")
        await enforce_limit(self._session, shop, "max_partners", Partner)
        code = code.strip().lower()
        name = name.strip()
        if not code or not name:
            raise PartnerValidationError("partner code and name are required")
        exists = await self._session.scalar(
            select(Partner.id).where(Partner.shop_id == self._shop_id, Partner.code == code)
        )
        if exists is not None:
            raise InvalidStateError("partner code already exists in this shop")
        # Synthetic customer: negative telegram id derived after insert is
        # impossible (unique per shop), so allocate below current minimum.
        min_id = await self._session.scalar(
            select(func.min(Customer.telegram_user_id)).where(Customer.shop_id == self._shop_id)
        )
        synthetic_id = min(-1, int(min_id or 0) - 1)
        customer = Customer(
            shop_id=self._shop_id,
            telegram_user_id=synthetic_id,
            display_name=name,
            language="vi",
            language_chosen=True,
        )
        self._session.add(customer)
        await self._session.flush()
        partner = Partner(
            shop_id=self._shop_id,
            customer_id=customer.id,
            code=code,
            name=name,
            status="active",
        )
        self._session.add(partner)
        await self._session.flush()
        await self._wallet.get_or_create_wallet(customer.id)
        await record_admin_action(
            self._session,
            actor,
            "partner_created",
            target_type="partner",
            target_id=str(partner.id),
            detail={"code": code},
        )
        return partner

    async def list_partners(self) -> list[dict]:
        partners = list(
            (
                await self._session.execute(
                    select(Partner).where(Partner.shop_id == self._shop_id).order_by(Partner.id)
                )
            ).scalars()
        )
        return [
            {
                "id": p.id,
                "code": p.code,
                "name": p.name,
                "status": p.status,
                "balance_vnd": await self._wallet.balance(p.customer_id),
            }
            for p in partners
        ]

    async def set_partner_status(self, actor: Actor, partner_id: int, status: str) -> Partner:
        self._require_owner(actor)
        if status not in ("active", "suspended"):
            raise PartnerValidationError("status must be active or suspended")
        partner = await self._partner(partner_id)
        partner.status = status
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            f"partner_{status}",
            target_type="partner",
            target_id=str(partner.id),
        )
        return partner

    async def adjust_balance(
        self, actor: Actor, partner_id: int, amount_vnd: int, note: str = ""
    ) -> int:
        """Manual credit/debit with ledger entry + audit. Returns balance."""
        self._require_owner(actor)
        if amount_vnd == 0:
            raise PartnerValidationError("adjustment amount cannot be zero")
        partner = await self._partner(partner_id)
        entry, _created = await self._wallet.apply(
            partner.customer_id,
            amount_vnd,
            kind="partner_adjust",
            idempotency_key=f"partner-adjust:{partner.id}:{secrets.token_hex(8)}",
            ref_type="partner",
            ref_id=str(partner.id),
            note=note[:300],
        )
        await record_admin_action(
            self._session,
            actor,
            "partner_balance_adjusted",
            target_type="partner",
            target_id=str(partner.id),
            detail={"amount_vnd": amount_vnd, "balance_after_vnd": entry.balance_after_vnd},
        )
        return entry.balance_after_vnd

    async def create_api_key(
        self, actor: Actor, partner_id: int, name: str = ""
    ) -> tuple[PartnerApiKey, str]:
        self._require_owner(actor)
        partner = await self._partner(partner_id)
        raw_key = "sbp_" + secrets.token_urlsafe(32)
        key = PartnerApiKey(
            shop_id=self._shop_id,
            partner_id=partner.id,
            name=name.strip()[:100],
            key_prefix=raw_key[:12],
            key_hash=hash_api_key(raw_key),
            scopes=list(PARTNER_SCOPES),
            is_active=True,
        )
        self._session.add(key)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "partner_api_key_created",
            target_type="partner_api_key",
            target_id=str(key.id),
            detail={"partner_id": partner.id, "prefix": key.key_prefix},
        )
        return key, raw_key

    async def revoke_api_key(self, actor: Actor, key_id: int) -> PartnerApiKey:
        self._require_owner(actor)
        key = await self._session.scalar(
            select(PartnerApiKey).where(
                PartnerApiKey.shop_id == self._shop_id, PartnerApiKey.id == key_id
            )
        )
        if key is None:
            raise NotFoundError("partner api key not found")
        key.is_active = False
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "partner_api_key_revoked",
            target_type="partner_api_key",
            target_id=str(key.id),
        )
        return key

    async def set_wholesale_tier(
        self, actor: Actor, variant_id: int, min_quantity: int, unit_price_vnd: int
    ) -> WholesaleTier:
        self._require_owner(actor)
        if min_quantity <= 0 or unit_price_vnd < 0:
            raise PartnerValidationError("min_quantity > 0 and unit_price >= 0 required")
        variant = await self._session.scalar(
            select(Variant).where(Variant.shop_id == self._shop_id, Variant.id == variant_id)
        )
        if variant is None:
            raise NotFoundError("variant not found")
        tier = await self._session.scalar(
            select(WholesaleTier).where(
                WholesaleTier.shop_id == self._shop_id,
                WholesaleTier.variant_id == variant_id,
                WholesaleTier.min_quantity == min_quantity,
            )
        )
        if tier is None:
            tier = WholesaleTier(
                shop_id=self._shop_id,
                variant_id=variant_id,
                min_quantity=min_quantity,
                unit_price_vnd=unit_price_vnd,
                is_active=True,
            )
            self._session.add(tier)
        else:
            tier.unit_price_vnd = unit_price_vnd
            tier.is_active = True
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "wholesale_tier_set",
            target_type="variant",
            target_id=str(variant_id),
            detail={"min_quantity": min_quantity, "unit_price_vnd": unit_price_vnd},
        )
        return tier

    async def remove_wholesale_tier(
        self, actor: Actor, variant_id: int, min_quantity: int
    ) -> WholesaleTier:
        self._require_owner(actor)
        tier = await self._session.scalar(
            select(WholesaleTier).where(
                WholesaleTier.shop_id == self._shop_id,
                WholesaleTier.variant_id == variant_id,
                WholesaleTier.min_quantity == min_quantity,
            )
        )
        if tier is None:
            raise NotFoundError("wholesale tier not found")
        tier.is_active = False
        await self._session.flush()
        return tier

    async def set_min_order_qty(self, actor: Actor, variant_id: int, min_qty: int) -> Variant:
        self._require_owner(actor)
        if min_qty <= 0:
            raise PartnerValidationError("min_order_qty must be positive")
        variant = await self._session.scalar(
            select(Variant).where(Variant.shop_id == self._shop_id, Variant.id == variant_id)
        )
        if variant is None:
            raise NotFoundError("variant not found")
        variant.min_order_qty = min_qty
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "variant_min_order_qty_set",
            target_type="variant",
            target_id=str(variant_id),
            detail={"min_order_qty": min_qty},
        )
        return variant

    # -- partner-facing ------------------------------------------------------

    async def _tiers(self, variant_id: int) -> list[WholesaleTier]:
        return list(
            (
                await self._session.execute(
                    select(WholesaleTier)
                    .where(
                        WholesaleTier.shop_id == self._shop_id,
                        WholesaleTier.variant_id == variant_id,
                        WholesaleTier.is_active.is_(True),
                    )
                    .order_by(WholesaleTier.min_quantity)
                )
            ).scalars()
        )

    async def _stock(self, variant: Variant) -> int | None:
        if variant.delivery_kind == "manual":
            return None
        return int(
            await self._session.scalar(
                select(func.count())
                .select_from(StockItem)
                .where(
                    StockItem.shop_id == self._shop_id,
                    StockItem.variant_id == variant.id,
                    StockItem.status == "available",
                )
            )
            or 0
        )

    async def _product_dict(self, product: Product, variant: Variant) -> dict:
        category = await self._session.get(Category, product.category_id)
        tiers = await self._tiers(variant.id)
        name = product.name
        if variant.label:
            name = f"{product.name} — {variant.label}"
        return {
            "id": variant.id,
            "product_id": product.id,
            "name": name,
            "product_name": product.name,
            "variant_label": variant.label,
            "duration_label": variant.duration_label,
            "warranty_kind": variant.warranty_kind,
            "delivery_kind": variant.delivery_kind,
            "price": variant.price_vnd,
            "description": product.description,
            "category_id": product.category_id,
            "category_name": category.name if category else None,
            "stock": await self._stock(variant),
            "minimumOrderQuantity": variant.min_order_qty or 1,
            "wholesale_tiers": [
                {"minQuantity": t.min_quantity, "unitPrice": t.unit_price_vnd} for t in tiers
            ],
        }

    async def list_products(self) -> list[dict]:
        rows = (
            await self._session.execute(
                select(Product, Variant)
                .join(Variant, Variant.product_id == Product.id)
                .where(
                    Product.shop_id == self._shop_id,
                    Product.is_visible.is_(True),
                    Variant.shop_id == self._shop_id,
                    Variant.is_visible.is_(True),
                )
                .order_by(Product.sort_order, Variant.sort_order, Variant.id)
            )
        ).all()
        return [await self._product_dict(product, variant) for product, variant in rows]

    async def get_product(self, variant_id: int) -> dict:
        row = (
            await self._session.execute(
                select(Product, Variant)
                .join(Variant, Variant.product_id == Product.id)
                .where(
                    Product.shop_id == self._shop_id,
                    Product.is_visible.is_(True),
                    Variant.shop_id == self._shop_id,
                    Variant.is_visible.is_(True),
                    Variant.id == variant_id,
                )
            )
        ).first()
        if row is None:
            raise NotFoundError("product not found")
        return await self._product_dict(row[0], row[1])

    async def balance(self, partner: Partner) -> int:
        return await self._wallet.balance(partner.customer_id)

    async def wholesale_unit_price(self, variant: Variant, qty: int) -> int:
        price = variant.price_vnd
        for tier in await self._tiers(variant.id):
            if qty >= tier.min_quantity:
                price = min(price, tier.unit_price_vnd)
        return price

    async def place_order(
        self, partner: Partner, variant_id: int, qty: int, *, idempotency_key: str
    ) -> CheckoutResult:
        if partner.status != "active":
            raise PartnerSuspendedError("partner account is suspended")
        if not idempotency_key or len(idempotency_key) > 150:
            raise PartnerValidationError("Idempotency-Key header is required")
        variant = await self._session.scalar(
            select(Variant).where(
                Variant.shop_id == self._shop_id,
                Variant.id == variant_id,
                Variant.is_visible.is_(True),
            )
        )
        if variant is None:
            raise NotFoundError("product not found")
        if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
            raise PartnerValidationError("qty must be a positive integer")
        if qty < (variant.min_order_qty or 1):
            raise PartnerValidationError(f"quantity below minimum {variant.min_order_qty or 1}")
        unit_price = await self.wholesale_unit_price(variant, qty)
        orders = OrderService(self._session, self._shop_id, self._cipher)
        return await orders.buy_with_wallet(
            partner.customer_id,
            variant_id,
            qty,
            idempotency_key=f"partner:{partner.id}:{idempotency_key}",
            unit_price_override_vnd=unit_price,
            payment_method="partner_balance",
            skip_loyalty=True,
            bypass_qty_limits=True,
        )

    async def _order_dict(self, order: Order, *, with_accounts: bool) -> dict:
        items = list(
            (
                await self._session.execute(
                    select(OrderItem).where(
                        OrderItem.shop_id == self._shop_id, OrderItem.order_id == order.id
                    )
                )
            ).scalars()
        )
        accounts: list[str] = []
        if with_accounts:
            deliveries = list(
                (
                    await self._session.execute(
                        select(Delivery).where(
                            Delivery.shop_id == self._shop_id,
                            Delivery.order_id == order.id,
                            Delivery.status == "delivered",
                        )
                    )
                ).scalars()
            )
            for delivery in deliveries:
                if delivery.content_encrypted:
                    accounts.append(self._cipher.decrypt(delivery.content_encrypted))
                elif delivery.stock_item_id:
                    stock = await self._session.get(StockItem, delivery.stock_item_id)
                    if stock is not None:
                        accounts.append(self._cipher.decrypt(stock.content_encrypted))
        status = "completed" if order.status == "delivered" else order.status
        return {
            "orderId": order.id,
            "status": status,
            "totalAmount": order.total_vnd,
            "paymentMethod": order.payment_method,
            "createdAt": aware(order.created_at).isoformat() if order.created_at else None,
            "items": [
                {
                    "productId": item.variant_id,
                    "productName": item.product_name,
                    "variantLabel": item.variant_label,
                    "quantity": item.qty,
                    "unitPrice": item.unit_price_vnd,
                    **({"accounts": accounts} if with_accounts else {}),
                }
                for item in items
            ],
        }

    async def orders_history(self, partner: Partner, *, page: int = 1, per_page: int = 20) -> dict:
        page = max(1, page)
        per_page = max(1, min(per_page, 100))
        base = select(Order).where(
            Order.shop_id == self._shop_id,
            Order.customer_id == partner.customer_id,
            Order.payment_method == "partner_balance",
        )
        total = int(
            await self._session.scalar(select(func.count()).select_from(base.subquery())) or 0
        )
        orders = list(
            (
                await self._session.execute(
                    base.order_by(Order.id.desc()).offset((page - 1) * per_page).limit(per_page)
                )
            ).scalars()
        )
        return {
            "items": [await self._order_dict(order, with_accounts=False) for order in orders],
            "pagination": {
                "currentPage": page,
                "perPage": per_page,
                "total": total,
                "lastPage": max(1, (total + per_page - 1) // per_page),
            },
        }

    async def get_order(self, partner: Partner, order_id: int) -> dict:
        order = await self._session.scalar(
            select(Order).where(
                Order.shop_id == self._shop_id,
                Order.id == order_id,
                Order.customer_id == partner.customer_id,
                Order.payment_method == "partner_balance",
            )
        )
        if order is None:
            raise NotFoundError("order not found")
        return await self._order_dict(order, with_accounts=True)


async def authenticate_partner_key(session: AsyncSession, raw_key: str) -> PartnerAuth | None:
    """Return auth, or raise PartnerSuspendedError for a suspended partner."""
    if not raw_key:
        return None
    key = await session.scalar(
        select(PartnerApiKey).where(
            PartnerApiKey.key_hash == hash_api_key(raw_key),
            PartnerApiKey.is_active.is_(True),
        )
    )
    if key is None or "partner" not in (key.scopes or []):
        return None
    if key.expires_at is not None and aware(key.expires_at) <= utcnow():
        return None
    partner = await session.scalar(
        select(Partner).where(Partner.shop_id == key.shop_id, Partner.id == key.partner_id)
    )
    if partner is None:
        return None
    if partner.status != "active":
        raise PartnerSuspendedError("partner account is suspended")
    key.last_used_at = utcnow()
    await session.flush()
    return PartnerAuth(partner=partner, key=key)


__all__ = [
    "InsufficientBalanceError",
    "OutOfStockError",
    "PartnerAuth",
    "PartnerService",
    "PartnerSuspendedError",
    "PartnerValidationError",
    "authenticate_partner_key",
]
