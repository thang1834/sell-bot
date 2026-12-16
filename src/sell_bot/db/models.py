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

    bot: Mapped[ShopBot | None] = relationship(back_populates="shop", uselist=False)
    payment_config: Mapped[ShopPaymentConfig | None] = relationship(
        back_populates="shop", uselist=False
    )

    __table_args__ = (
        CheckConstraint("status IN ('trial', 'active', 'locked')", name="ck_shops_status"),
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
