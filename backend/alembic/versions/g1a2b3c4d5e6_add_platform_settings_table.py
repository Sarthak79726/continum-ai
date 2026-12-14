"""add_platform_settings_table

Revision ID: g1a2b3c4d5e6
Revises: e9a4c2d1f8b0
Create Date: 2026-12-14 08:30:00.000000

Safely creates the `platform_settings` table for persisted server-side AI engine configuration.
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


revision: str = "g1a2b3c4d5e6"
down_revision: Union[str, Sequence[str], None] = "e9a4c2d1f8b0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        inspector = sa.inspect(bind)
        if "platform_settings" in inspector.get_table_names():
            return
    op.create_table(
        "platform_settings",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("setting_key", sa.String(length=120), nullable=False),
        sa.Column("setting_value", sa.Text(), nullable=True),
        sa.Column("is_secret", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_platform_settings_setting_key", "platform_settings", ["setting_key"], unique=True)


def downgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        inspector = sa.inspect(bind)
        if "platform_settings" not in inspector.get_table_names():
            return
    op.drop_index("ix_platform_settings_setting_key", table_name="platform_settings")
    op.drop_table("platform_settings")
