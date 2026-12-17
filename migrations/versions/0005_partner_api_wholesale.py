"""partner api wholesale partners tiers keys

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3d4e5f6a7b8"
down_revision: str | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PK = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
TS = sa.DateTime(timezone=True)


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", TS, server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
    ]


def upgrade() -> None:
    op.add_column(
        "variants",
        sa.Column("min_order_qty", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_table(
        "partners",
        sa.Column("id", PK, nullable=False),
        sa.Column("customer_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("shop_id", sa.BigInteger(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("status IN ('active','suspended')", name="ck_partners_status"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["shop_id"], ["shops.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("shop_id", "code", name="uq_partners_shop_code"),
        sa.UniqueConstraint("shop_id", "customer_id", name="uq_partners_shop_customer"),
    )
    op.create_index("ix_partners_shop_id", "partners", ["shop_id"])
    op.create_index("ix_partners_shop_status", "partners", ["shop_id", "status"])
    op.create_table(
        "partner_api_keys",
        sa.Column("id", PK, nullable=False),
        sa.Column("partner_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("key_prefix", sa.String(length=20), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("last_used_at", TS, nullable=True),
        sa.Column("expires_at", TS, nullable=True),
        sa.Column("shop_id", sa.BigInteger(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(["partner_id"], ["partners.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["shop_id"], ["shops.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_hash"),
    )
    op.create_index("ix_partner_api_keys_partner_id", "partner_api_keys", ["partner_id"])
    op.create_index("ix_partner_api_keys_shop_id", "partner_api_keys", ["shop_id"])
    op.create_index(
        "ix_partner_api_keys_shop_active", "partner_api_keys", ["shop_id", "is_active"]
    )
    op.create_table(
        "wholesale_tiers",
        sa.Column("id", PK, nullable=False),
        sa.Column("variant_id", sa.BigInteger(), nullable=False),
        sa.Column("min_quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_vnd", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("shop_id", sa.BigInteger(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("min_quantity > 0", name="ck_wholesale_min_qty"),
        sa.CheckConstraint("unit_price_vnd >= 0", name="ck_wholesale_price"),
        sa.ForeignKeyConstraint(["variant_id"], ["variants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["shop_id"], ["shops.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "shop_id", "variant_id", "min_quantity", name="uq_wholesale_shop_variant_min"
        ),
    )
    op.create_index("ix_wholesale_tiers_variant_id", "wholesale_tiers", ["variant_id"])
    op.create_index("ix_wholesale_tiers_shop_id", "wholesale_tiers", ["shop_id"])
    op.create_index(
        "ix_wholesale_shop_variant", "wholesale_tiers", ["shop_id", "variant_id", "min_quantity"]
    )


def downgrade() -> None:
    op.drop_table("wholesale_tiers")
    op.drop_table("partner_api_keys")
    op.drop_table("partners")
    op.drop_column("variants", "min_order_qty")
