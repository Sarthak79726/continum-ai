"""add_employee_handovers_table

Revision ID: f4b8c1d2e3a4
Revises: 075c38a1e43d
Create Date: 2026-12-07 19:55:00.000000

"""
from typing import Sequence, Union

from alembic import op, context
import sqlalchemy as sa


revision: str = "f4b8c1d2e3a4"
down_revision: Union[str, Sequence[str], None] = "075c38a1e43d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables() -> set[str]:
    if context.is_offline_mode():
        return set()
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    """Create directional employee_handovers table safely if absent."""
    existing = _existing_tables()
    if "employee_handovers" not in existing:
        op.create_table(
            "employee_handovers",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("departing_employee_id", sa.Integer(), nullable=False),
            sa.Column("successor_employee_id", sa.Integer(), nullable=True),
            sa.Column("initiated_by_user_id", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(length=50), nullable=False),
            sa.Column("initiation_notes", sa.Text(), nullable=True),
            sa.Column("evidence_reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("acknowledged_at", sa.DateTime(), nullable=True),
            sa.Column("acknowledged_by_user_id", sa.Integer(), nullable=True),
            sa.Column("acknowledged_by_name", sa.String(length=100), nullable=True),
            sa.Column("acknowledgement_comments", sa.Text(), nullable=True),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["departing_employee_id"], ["employee_profiles.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["successor_employee_id"], ["employee_profiles.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["initiated_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["acknowledged_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_employee_handovers_id"), "employee_handovers", ["id"], unique=False)
        op.create_index(op.f("ix_employee_handovers_project_id"), "employee_handovers", ["project_id"], unique=False)
        op.create_index(
            op.f("ix_employee_handovers_departing_employee_id"),
            "employee_handovers",
            ["departing_employee_id"],
            unique=False,
        )
        op.create_index(
            op.f("ix_employee_handovers_successor_employee_id"),
            "employee_handovers",
            ["successor_employee_id"],
            unique=False,
        )


def downgrade() -> None:
    """Drop employee_handovers table on explicit downgrade."""
    existing = _existing_tables()
    if "employee_handovers" in existing:
        op.drop_index(op.f("ix_employee_handovers_successor_employee_id"), table_name="employee_handovers")
        op.drop_index(op.f("ix_employee_handovers_departing_employee_id"), table_name="employee_handovers")
        op.drop_index(op.f("ix_employee_handovers_project_id"), table_name="employee_handovers")
        op.drop_index(op.f("ix_employee_handovers_id"), table_name="employee_handovers")
        op.drop_table("employee_handovers")
