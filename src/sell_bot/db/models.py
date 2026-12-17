"""Phase 0 tables: platform, shops, bots, customers, roles, audit, plans, payment config.

Later phases add catalog, stock, wallet, orders and tickets. Every business
table carries ``shop_id``; secrets are stored only in ``*_encrypted`` columns.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from sell_bot.db.base import Base, ShopScopedMixin, TimestampMixin

# PostgreSQL bigint primary keys; SQLite needs INTEGER for autoincrement in tests.
BigIntPK = BigInteger().with_variant(Integer, "sqlite")


class ShopStatus(StrEnum):
    TRIAL = "trial"
    ACTIVE = "active"
    LOCKED = "locked"


class ShopMemberRole(StrEnum):
    OWNER = "owner"
    STAFF = "staff"


class SubscriptionStatus(StrEnum):
    TRIAL = "trial"
    ACTIVE = "active"
    GRACE = "grace"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class ServicePlan(Base, TimestampMixin):
    __tablename__ = "service_plans"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    # Business-configured limits, e.g. {"max_products": 100, "max_broadcasts_per_month": 4}.
    limits: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    price_vnd: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (CheckConstraint("price_vnd >= 0", name="ck_service_plans_price"),)


class Shop(Base, TimestampMixin):
    __tablename__ = "shops"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ShopStatus.TRIAL.value, index=True
    )
    plan_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("service_plans.id", ondelete="SET NULL"), nullable=True
    )
    plan_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    low_stock_threshold: Mapped[int] = mapped_column(Integer, nullable=False, default=3)

    bot: Mapped[ShopBot | None] = relationship(back_populates="shop", uselist=False)
    payment_config: Mapped[ShopPaymentConfig | None] = relationship(
        back_populates="shop", uselist=False
    )

    __table_args__ = (
        CheckConstraint("status IN ('trial', 'active', 'locked')", name="ck_shops_status"),
        CheckConstraint("low_stock_threshold >= 0", name="ck_shops_low_stock_threshold"),
    )


class ShopSubscription(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "shop_subscriptions"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    plan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("service_plans.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=SubscriptionStatus.TRIAL.value
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "status IN ('trial', 'active', 'grace', 'expired', 'cancelled')",
            name="ck_shop_subscriptions_status",
        ),
        Index("ix_shop_subscriptions_shop_status", "shop_id", "status"),
    )


class ShopBot(Base, ShopScopedMixin, TimestampMixin):
    """One active Telegram bot per shop; the token is stored encrypted."""

    __tablename__ = "shop_bots"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    telegram_bot_id: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True)
    username: Mapped[str] = mapped_column(String(100), nullable=False)
    token_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    shop: Mapped[Shop] = relationship(back_populates="bot")

    __table_args__ = (UniqueConstraint("shop_id", name="uq_shop_bots_shop"),)


class ShopPaymentConfig(Base, ShopScopedMixin, TimestampMixin):
    """VietQR receiving info plus the shop GAS reconciliation endpoint.

    Never contains bank login credentials: those stay in the shop's own
    Apps Script properties (see docs/03-backend-data/payment-vcb-hybrid.md).
    """

    __tablename__ = "shop_payment_configs"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    bank_code: Mapped[str] = mapped_column(String(20), nullable=False, default="970436")
    account_no: Mapped[str] = mapped_column(String(50), nullable=False)
    account_name: Mapped[str] = mapped_column(String(200), nullable=False)
    gas_endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    gas_secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    # gas (default) | vcb_direct (feature 42, off unless the shop opts in)
    reconciliation_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="gas")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    shop: Mapped[Shop] = relationship(back_populates="payment_config")

    __table_args__ = (UniqueConstraint("shop_id", name="uq_shop_payment_configs_shop"),)


class Customer(Base, ShopScopedMixin, TimestampMixin):
    """A Telegram user as seen by one shop; the same person differs per shop."""

    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    username: Mapped[str | None] = mapped_column(String(100))
    language: Mapped[str] = mapped_column(String(5), nullable=False, default="vi")
    language_chosen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_blocked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    broadcast_opt_out: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    referral_code: Mapped[str | None] = mapped_column(String(50))

    __table_args__ = (
        UniqueConstraint("shop_id", "telegram_user_id", name="uq_customers_shop_user"),
        UniqueConstraint("shop_id", "referral_code", name="uq_customers_shop_referral"),
        CheckConstraint("language IN ('vi', 'en')", name="ck_customers_language"),
    )


class ShopMember(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "shop_members"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    role: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ShopMemberRole.STAFF.value
    )

    __table_args__ = (
        UniqueConstraint("shop_id", "telegram_user_id", name="uq_shop_members_shop_user"),
        CheckConstraint("role IN ('owner', 'staff')", name="ck_shop_members_role"),
    )


class PlatformAdmin(Base, TimestampMixin):
    __tablename__ = "platform_admins"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AuditLog(Base, TimestampMixin):
    """Append-only record of administrative actions. Never store secrets in detail."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    shop_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("shops.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_telegram_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    actor_role: Mapped[str] = mapped_column(String(30), nullable=False)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    target_type: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    target_id: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    __table_args__ = (
        Index("ix_audit_logs_shop_created", "shop_id", "created_at"),
        Index("ix_audit_logs_actor", "actor_telegram_id"),
    )


class WarrantyKind(StrEnum):
    NONE = "none"  # KBH
    H24 = "h24"  # BH24H
    FULL = "full"  # BHF
    CUSTOM = "custom"


class DeliveryKind(StrEnum):
    ACCOUNT = "account"
    SLOT = "slot"
    KEY = "key"
    CREDIT = "credit"
    TOKEN = "token"
    MANUAL = "manual"


class StockStatus(StrEnum):
    AVAILABLE = "available"
    RESERVED = "reserved"
    SOLD = "sold"
    VOID = "void"


class OrderStatus(StrEnum):
    PENDING_PAYMENT = "pending_payment"
    PAID = "paid"
    AWAITING_DELIVERY = "awaiting_delivery"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    REFUNDED = "refunded"


class Category(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_visible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    __table_args__ = (Index("ix_categories_shop_sort", "shop_id", "sort_order", "id"),)


class Product(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    category_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    image_file_id: Mapped[str | None] = mapped_column(String(300))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_visible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    __table_args__ = (
        Index("ix_products_shop_category_sort", "shop_id", "category_id", "sort_order"),
    )


class Variant(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "variants"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    product_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    duration_label: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    duration_days: Mapped[int | None] = mapped_column(Integer)
    warranty_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="none")
    warranty_days: Mapped[int | None] = mapped_column(Integer)
    delivery_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="account")
    price_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    max_qty_per_order: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    max_qty_per_customer: Mapped[int | None] = mapped_column(Integer)
    min_order_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_visible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    __table_args__ = (
        CheckConstraint("price_vnd >= 0", name="ck_variants_price"),
        CheckConstraint("max_qty_per_order > 0", name="ck_variants_max_qty"),
        CheckConstraint(
            "warranty_kind IN ('none','h24','full','custom')", name="ck_variants_warranty"
        ),
        CheckConstraint(
            "delivery_kind IN ('account','slot','key','credit','token','manual')",
            name="ck_variants_delivery",
        ),
    )


class Wallet(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "wallets"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    balance_vnd: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    __table_args__ = (
        UniqueConstraint("shop_id", "customer_id", name="uq_wallets_shop_customer"),
        CheckConstraint("balance_vnd >= 0", name="ck_wallets_balance"),
    )


class LedgerEntry(Base, ShopScopedMixin, TimestampMixin):
    """Append-only wallet ledger; balance is derived and cached on wallets."""

    __tablename__ = "ledger_entries"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    wallet_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    amount_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_after_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(50), nullable=False)
    ref_type: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    ref_id: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    note: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    __table_args__ = (
        UniqueConstraint("shop_id", "idempotency_key", name="uq_ledger_shop_idempotency"),
        CheckConstraint("amount_vnd <> 0", name="ck_ledger_amount_nonzero"),
        CheckConstraint("balance_after_vnd >= 0", name="ck_ledger_balance_after"),
        Index("ix_ledger_shop_customer_created", "shop_id", "customer_id", "created_at"),
    )


class Order(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending_payment")
    total_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    discount_vnd: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payment_method: Mapped[str] = mapped_column(String(30), nullable=False, default="transfer")
    promo_code_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    loyalty_discount_vnd: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    flash_sale_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    flash_units: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    flash_claim_status: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    stars_amount: Mapped[int | None] = mapped_column(Integer)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint("shop_id", "idempotency_key", name="uq_orders_shop_idempotency"),
        CheckConstraint("total_vnd >= 0 AND discount_vnd >= 0", name="ck_orders_amounts"),
        CheckConstraint(
            "status IN ('pending_payment','paid','awaiting_delivery','delivered',"
            "'cancelled','expired','refunded')",
            name="ck_orders_status",
        ),
        Index("ix_orders_shop_customer_created", "shop_id", "customer_id", "created_at"),
        Index("ix_orders_shop_status", "shop_id", "status"),
    )


class OrderItem(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    variant_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("variants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    product_name: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    variant_label: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    warranty_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("qty > 0 AND unit_price_vnd >= 0", name="ck_order_items_qty_price"),
    )


class StockItem(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "stock_items"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    variant_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("variants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    content_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="available")
    reserved_order_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    reserved_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sold_order_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    sold_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    void_reason: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint(
            "shop_id", "variant_id", "content_hash", name="uq_stock_shop_variant_hash"
        ),
        CheckConstraint("status IN ('available','reserved','sold','void')", name="ck_stock_status"),
        Index("ix_stock_shop_variant_status", "shop_id", "variant_id", "status"),
    )


class Reservation(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "reservations"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    stock_item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("stock_items.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        UniqueConstraint("order_id", "stock_item_id", name="uq_reservations_order_stock"),
        CheckConstraint(
            "status IN ('active','released','consumed','expired')", name="ck_reservations_status"
        ),
        Index("ix_reservations_shop_status_expiry", "shop_id", "status", "expires_at"),
    )


class Delivery(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "deliveries"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    order_item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("order_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    stock_item_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("stock_items.id", ondelete="SET NULL")
    )
    content_encrypted: Mapped[str | None] = mapped_column(Text)
    warranty_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by_delivery_id: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="delivered")
    __table_args__ = (
        CheckConstraint(
            "status IN ('delivered','replaced','refunded')", name="ck_deliveries_status"
        ),
        Index("ix_deliveries_shop_order", "shop_id", "order_id"),
    )


class PaymentIntent(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "payment_intents"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    order_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # order | topup
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    amount_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint("shop_id", "code", name="uq_payment_intents_shop_code"),
        CheckConstraint("kind IN ('order','topup')", name="ck_payment_intents_kind"),
        CheckConstraint(
            "status IN ('pending','matched','expired','manual_review','cancelled')",
            name="ck_payment_intents_status",
        ),
        CheckConstraint("amount_vnd > 0", name="ck_payment_intents_amount"),
        Index("ix_payment_intents_shop_status_expiry", "shop_id", "status", "expires_at"),
    )


class PaymentTransaction(Base, ShopScopedMixin, TimestampMixin):
    """Bank transaction recorded once per shop; the dedupe anchor."""

    __tablename__ = "payment_transactions"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    bank_tx_id: Mapped[str] = mapped_column(String(200), nullable=False)
    payment_intent_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("payment_intents.id", ondelete="SET NULL"), index=True
    )
    amount_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    transacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("shop_id", "bank_tx_id", name="uq_payment_tx_shop_bank_tx"),)


# -- Phase 2: operations (features 25-36) ------------------------------------


class PromoCode(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "promo_codes"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # percent | fixed
    value: Mapped[int] = mapped_column(Integer, nullable=False)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    max_uses: Mapped[int | None] = mapped_column(Integer)
    max_uses_per_customer: Mapped[int | None] = mapped_column(Integer)
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    variant_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    __table_args__ = (
        UniqueConstraint("shop_id", "code", name="uq_promo_codes_shop_code"),
        CheckConstraint("kind IN ('percent','fixed')", name="ck_promo_codes_kind"),
        CheckConstraint("value > 0", name="ck_promo_codes_value"),
        CheckConstraint("kind <> 'percent' OR value <= 100", name="ck_promo_codes_percent_max"),
        CheckConstraint("used_count >= 0", name="ck_promo_codes_used"),
        Index("ix_promo_codes_shop_active", "shop_id", "is_active"),
    )


class PromoRedemption(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "promo_redemptions"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    promo_code_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("promo_codes.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    discount_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="reserved")
    __table_args__ = (
        UniqueConstraint("shop_id", "order_id", name="uq_promo_redemptions_shop_order"),
        CheckConstraint(
            "status IN ('reserved','redeemed','released')", name="ck_promo_redemptions_status"
        ),
        CheckConstraint("discount_vnd >= 0", name="ck_promo_redemptions_discount"),
        Index(
            "ix_promo_redemptions_promo_customer",
            "shop_id",
            "promo_code_id",
            "customer_id",
            "status",
        ),
    )


class WarrantyTicket(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "warranty_tickets"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    delivery_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("deliveries.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="open")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    resolution: Mapped[str] = mapped_column(Text, nullable=False, default="")
    refund_vnd: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    replacement_delivery_id: Mapped[int | None] = mapped_column(BigInteger)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by_telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    __table_args__ = (
        CheckConstraint(
            "status IN ('open','replaced','refunded','rejected')",
            name="ck_warranty_tickets_status",
        ),
        CheckConstraint("refund_vnd >= 0", name="ck_warranty_tickets_refund"),
        Index("ix_warranty_tickets_shop_status", "shop_id", "status", "id"),
    )


class StockAlertSubscription(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "stock_alert_subscriptions"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    variant_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("variants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint(
            "shop_id", "customer_id", "variant_id", name="uq_stock_alerts_shop_customer_variant"
        ),
        CheckConstraint(
            "status IN ('active','notified','cancelled')", name="ck_stock_alerts_status"
        ),
        Index("ix_stock_alerts_shop_variant_status", "shop_id", "variant_id", "status"),
    )


class BroadcastCampaign(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "broadcast_campaigns"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    recipient_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sent_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_telegram_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','sending','done','failed')", name="ck_broadcast_campaigns_status"
        ),
        Index("ix_broadcast_campaigns_shop_created", "shop_id", "created_at"),
    )


class BroadcastDelivery(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "broadcast_deliveries"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("broadcast_campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    error: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint(
            "shop_id",
            "campaign_id",
            "customer_id",
            name="uq_broadcast_deliveries_campaign_customer",
        ),
        CheckConstraint(
            "status IN ('queued','sent','failed','skipped')", name="ck_broadcast_deliveries_status"
        ),
    )


class CustomerBlock(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "customer_blocks"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    reason: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    blocked_by_telegram_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    unblocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (Index("ix_customer_blocks_shop_customer", "shop_id", "customer_id"),)


class ManualReconciliationCase(Base, ShopScopedMixin, TimestampMixin):
    """Queue for transfers with wrong code / under / over payment (feature 34)."""

    __tablename__ = "manual_reconciliation_cases"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    bank_tx_id: Mapped[str] = mapped_column(String(200), nullable=False)
    amount_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payment_code: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    customer_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    payment_intent_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="open")
    resolution: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by_telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    __table_args__ = (
        UniqueConstraint("shop_id", "bank_tx_id", name="uq_manual_recon_shop_bank_tx"),
        CheckConstraint(
            "status IN ('open','credited','assigned','refunded','rejected')",
            name="ck_manual_recon_status",
        ),
        CheckConstraint("amount_vnd <> 0", name="ck_manual_recon_amount"),
        Index("ix_manual_recon_shop_status", "shop_id", "status", "id"),
    )


# -- Phase 3: growth, mini app, public API, VCB direct, Stars (37-44) -------


class ShopGrowthConfig(Base, ShopScopedMixin, TimestampMixin):
    """Per-shop growth/payment toggles (37, 38, 43). One row per shop."""

    __tablename__ = "shop_growth_configs"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    referral_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Basis points: 500 = 5% of the paid order total.
    referral_commission_bps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # [{"name": "Bạc", "min_spent_vnd": 1000000, "discount_percent": 3}, ...]
    loyalty_tiers: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    stars_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # VND value of one Telegram Star for pricing; shop-configured.
    vnd_per_star: Mapped[int] = mapped_column(Integer, nullable=False, default=500)
    # Card/crypto stay off until legal/operational conditions are met (43).
    card_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    crypto_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    __table_args__ = (
        UniqueConstraint("shop_id", name="uq_shop_growth_configs_shop"),
        CheckConstraint(
            "referral_commission_bps BETWEEN 0 AND 10000", name="ck_growth_referral_bps"
        ),
        CheckConstraint("vnd_per_star > 0", name="ck_growth_vnd_per_star"),
    )


class ReferralAttribution(Base, ShopScopedMixin, TimestampMixin):
    """Who referred whom in one shop; a customer is referred at most once."""

    __tablename__ = "referral_attributions"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    referrer_customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    referred_customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    code_used: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    __table_args__ = (
        UniqueConstraint(
            "shop_id", "referred_customer_id", name="uq_referral_shop_referred"
        ),
        CheckConstraint(
            "referrer_customer_id <> referred_customer_id", name="ck_referral_not_self"
        ),
        CheckConstraint("status IN ('active','void')", name="ck_referral_status"),
        Index("ix_referral_shop_referrer", "shop_id", "referrer_customer_id"),
    )


class ReferralCommission(Base, ShopScopedMixin, TimestampMixin):
    """One commission per paid order; wallet credit is idempotent by order."""

    __tablename__ = "referral_commissions"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    referrer_customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    referred_customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    amount_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    commission_bps: Mapped[int] = mapped_column(Integer, nullable=False)
    __table_args__ = (
        UniqueConstraint("shop_id", "order_id", name="uq_referral_commission_shop_order"),
        CheckConstraint("amount_vnd > 0", name="ck_referral_commission_amount"),
    )


class FlashSale(Base, ShopScopedMixin, TimestampMixin):
    """Time-boxed sale price with a hard unit cap (39)."""

    __tablename__ = "flash_sales"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    variant_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("variants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sale_price_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    max_units: Mapped[int] = mapped_column(Integer, nullable=False)
    sold_units: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    __table_args__ = (
        CheckConstraint("sale_price_vnd >= 0", name="ck_flash_sales_price"),
        CheckConstraint("max_units > 0 AND sold_units >= 0", name="ck_flash_sales_units"),
        CheckConstraint("ends_at > starts_at", name="ck_flash_sales_window"),
        Index("ix_flash_sales_shop_variant_window", "shop_id", "variant_id", "starts_at"),
    )


class ShopApiKey(Base, ShopScopedMixin, TimestampMixin):
    """Public API key; only its SHA-256 hash is stored, shown once (41)."""

    __tablename__ = "shop_api_keys"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    key_prefix: Mapped[str] = mapped_column(String(20), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    scopes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (Index("ix_shop_api_keys_shop_active", "shop_id", "is_active"),)


class WebhookEndpoint(Base, ShopScopedMixin, TimestampMixin):
    __tablename__ = "webhook_endpoints"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    events: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    __table_args__ = (Index("ix_webhook_endpoints_shop_active", "shop_id", "is_active"),)


class WebhookDelivery(Base, ShopScopedMixin, TimestampMixin):
    """One signed webhook event delivery with bounded retries (41)."""

    __tablename__ = "webhook_deliveries"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    endpoint_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("webhook_endpoints.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    event_id: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint(
            "shop_id", "endpoint_id", "event_id", name="uq_webhook_delivery_event"
        ),
        CheckConstraint(
            "status IN ('pending','delivered','failed')", name="ck_webhook_delivery_status"
        ),
        Index("ix_webhook_deliveries_due", "status", "next_attempt_at"),
    )


class ShopVcbCredential(Base, ShopScopedMixin, TimestampMixin):
    """Encrypted VCB login for the direct adapter (42). Off by default.

    Unlike the GAS path the platform does hold these credentials (encrypted),
    which is why enabling it is an explicit per-shop opt-in.
    """

    __tablename__ = "shop_vcb_credentials"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    username_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    password_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    account_no: Mapped[str] = mapped_column(String(50), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    __table_args__ = (UniqueConstraint("shop_id", name="uq_shop_vcb_credentials_shop"),)


class StarsPayment(Base, ShopScopedMixin, TimestampMixin):
    """Telegram Stars charge recorded once per shop; dedupe anchor (43)."""

    __tablename__ = "stars_payments"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    telegram_charge_id: Mapped[str] = mapped_column(String(200), nullable=False)
    stars_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="paid")
    __table_args__ = (
        UniqueConstraint("shop_id", "telegram_charge_id", name="uq_stars_shop_charge"),
        CheckConstraint("stars_amount > 0", name="ck_stars_amount"),
    )


# -- Partner API: wholesale partners, tiers, partner keys --------------------


class Partner(Base, ShopScopedMixin, TimestampMixin):
    """Wholesale partner of one shop; balance lives in the linked wallet.

    The linked Customer row is synthetic (negative telegram id) so partner
    orders reuse the order/wallet/ledger flow without a Telegram account.
    """

    __tablename__ = "partners"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    __table_args__ = (
        UniqueConstraint("shop_id", "code", name="uq_partners_shop_code"),
        UniqueConstraint("shop_id", "customer_id", name="uq_partners_shop_customer"),
        CheckConstraint("status IN ('active','suspended')", name="ck_partners_status"),
        Index("ix_partners_shop_status", "shop_id", "status"),
    )


class PartnerApiKey(Base, ShopScopedMixin, TimestampMixin):
    """Partner API key; only its SHA-256 hash is stored, shown once."""

    __tablename__ = "partner_api_keys"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    partner_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("partners.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    key_prefix: Mapped[str] = mapped_column(String(20), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    scopes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (Index("ix_partner_api_keys_shop_active", "shop_id", "is_active"),)


class WholesaleTier(Base, ShopScopedMixin, TimestampMixin):
    """Wholesale unit price for a variant from a minimum quantity."""

    __tablename__ = "wholesale_tiers"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    variant_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("variants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    min_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    __table_args__ = (
        UniqueConstraint(
            "shop_id", "variant_id", "min_quantity", name="uq_wholesale_shop_variant_min"
        ),
        CheckConstraint("min_quantity > 0", name="ck_wholesale_min_qty"),
        CheckConstraint("unit_price_vnd >= 0", name="ck_wholesale_price"),
        Index("ix_wholesale_shop_variant", "shop_id", "variant_id", "min_quantity"),
    )

class ShopGoogleConfig(Base, ShopScopedMixin, TimestampMixin):
    """Per-shop Google Sheets/Drive sync target (secondary copy only).

    PostgreSQL stays the source of truth; Sheets/Drive are never read back
    as primary data. The service-account JSON lives on disk outside git.
    """

    __tablename__ = "shop_google_configs"
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    spreadsheet_id: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    drive_folder_id: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    sync_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sync_interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    backup_keep: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_status: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    last_sync_detail: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    last_backup_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_backup_status: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    last_backup_detail: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    __table_args__ = (
        UniqueConstraint("shop_id", name="uq_shop_google_configs_shop"),
        CheckConstraint("sync_interval_minutes >= 0", name="ck_google_sync_interval"),
        CheckConstraint("backup_keep > 0", name="ck_google_backup_keep"),
    )
