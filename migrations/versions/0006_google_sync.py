"""google sheets drive sync config

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: str | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PK = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "shop_google_configs",
        sa.Column("id", PK, nullable=False),
        sa.Column("spreadsheet_id", sa.String(length=200), nullable=False),
        sa.Column("drive_folder_id", sa.String(length=200), nullable=False),
        sa.Column("sync_enabled", sa.Boolean(), nullable=False),
        sa.Column("sync_interval_minutes", sa.Integer(), nullable=False),
        sa.Column("backup_keep", sa.Integer(), nullable=False),
        sa.Column("last_sync_at", TS, nullable=True),
        sa.Column("last_sync_status", sa.String(length=20), nullable=False),
        sa.Column("last_sync_detail", sa.String(length=500), nullable=False),
        sa.Column("last_backup_at", TS, nullable=True),
        sa.Column("last_backup_status", sa.String(length=20), nullable=False),
        sa.Column("last_backup_detail", sa.String(length=500), nullable=False),
        sa.Column("shop_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at", TS, server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.Column(
            "updated_at", TS, server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.CheckConstraint("sync_interval_minutes >= 0", name="ck_google_sync_interval"),
        sa.CheckConstraint("backup_keep > 0", name="ck_google_backup_keep"),
        sa.ForeignKeyConstraint(["shop_id"], ["shops.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("shop_id", name="uq_shop_google_configs_shop"),
    )
    op.create_index("ix_shop_google_configs_shop_id", "shop_google_configs", ["shop_id"])


def downgrade() -> None:
    op.drop_table("shop_google_configs")
