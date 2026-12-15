"""add_github_app_installations

Revision ID: h2b3c4d5e6f7
Revises: g1a2b3c4d5e6
Create Date: 2026-12-15 14:20:00.000000

Safely creates github_app_installations and github_oauth_states tables and adds
nullable installation_id / auth_method / retention_policy columns to source_connections.
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


revision: str = "h2b3c4d5e6f7"
down_revision: Union[str, Sequence[str], None] = "g1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    existing_tables: set = set()
    existing_source_cols: set = set()
    if not context.is_offline_mode():
        bind = op.get_bind()
        inspector = sa.inspect(bind)
        existing_tables = set(inspector.get_table_names())
        if "source_connections" in existing_tables:
            existing_source_cols = {c["name"] for c in inspector.get_columns("source_connections")}

    if "github_app_installations" not in existing_tables:
        op.create_table(
            "github_app_installations",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("installation_id", sa.Integer(), nullable=False),
            sa.Column("account_login", sa.String(length=150), nullable=False),
            sa.Column("account_type", sa.String(length=40), nullable=False, server_default="User"),
            sa.Column("account_avatar_url", sa.String(length=500), nullable=True),
            sa.Column("repository_selection", sa.String(length=40), nullable=False, server_default="selected"),
            sa.Column("selected_repos_json", sa.JSON(), nullable=True),
            sa.Column("permissions_json", sa.JSON(), nullable=True),
            sa.Column("encrypted_access_token", sa.Text(), nullable=True),
            sa.Column("token_expires_at", sa.DateTime(), nullable=True),
            sa.Column("status", sa.String(length=40), nullable=False, server_default="active"),
            sa.Column("last_webhook_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_github_app_installations_user_id", "github_app_installations", ["user_id"])
        op.create_index("ix_github_app_installations_installation_id", "github_app_installations", ["installation_id"], unique=True)
        op.create_index("ix_github_app_installations_account_login", "github_app_installations", ["account_login"])
        op.create_index("ix_github_app_installations_status", "github_app_installations", ["status"])

    if "github_oauth_states" not in existing_tables:
        op.create_table(
            "github_oauth_states",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("state_token", sa.String(length=128), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=True),
            sa.Column("redirect_path", sa.String(length=255), nullable=False, server_default="/sources"),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("used_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_github_oauth_states_state_token", "github_oauth_states", ["state_token"], unique=True)
        op.create_index("ix_github_oauth_states_user_id", "github_oauth_states", ["user_id"])
        op.create_index("ix_github_oauth_states_project_id", "github_oauth_states", ["project_id"])

    if "installation_id" not in existing_source_cols or "auth_method" not in existing_source_cols or "retention_policy" not in existing_source_cols:
        with op.batch_alter_table("source_connections") as batch_op:
            if "installation_id" not in existing_source_cols:
                batch_op.add_column(sa.Column("installation_id", sa.Integer(), nullable=True))
                batch_op.create_foreign_key(
                    "fk_source_connections_installation_id",
                    "github_app_installations",
                    ["installation_id"],
                    ["id"],
                    ondelete="SET NULL",
                )
                batch_op.create_index("ix_source_connections_installation_id", ["installation_id"])
            if "auth_method" not in existing_source_cols:
                batch_op.add_column(
                    sa.Column("auth_method", sa.String(length=32), nullable=False, server_default="public"),
                )
            if "retention_policy" not in existing_source_cols:
                batch_op.add_column(
                    sa.Column("retention_policy", sa.String(length=40), nullable=False, server_default="preserve_snapshots"),
                )


def downgrade() -> None:
    existing_tables: set = set()
    existing_source_cols: set = set()
    if not context.is_offline_mode():
        bind = op.get_bind()
        inspector = sa.inspect(bind)
        existing_tables = set(inspector.get_table_names())
        if "source_connections" in existing_tables:
            existing_source_cols = {c["name"] for c in inspector.get_columns("source_connections")}

    if any(c in existing_source_cols for c in ("retention_policy", "auth_method", "installation_id")):
        with op.batch_alter_table("source_connections") as batch_op:
            if "retention_policy" in existing_source_cols:
                batch_op.drop_column("retention_policy")
            if "auth_method" in existing_source_cols:
                batch_op.drop_column("auth_method")
            if "installation_id" in existing_source_cols:
                try:
                    batch_op.drop_index("ix_source_connections_installation_id")
                except Exception:
                    pass
                try:
                    batch_op.drop_constraint("fk_source_connections_installation_id", type_="foreignkey")
                except Exception:
                    pass
                batch_op.drop_column("installation_id")

    if "github_oauth_states" in existing_tables:
        op.drop_table("github_oauth_states")
    if "github_app_installations" in existing_tables:
        op.drop_table("github_app_installations")
