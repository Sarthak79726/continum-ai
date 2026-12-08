"""complete_platform_upgrade

Revision ID: d4e7f2a8b1c3
Revises: c2d9e4a1b7f0
Create Date: 2026-12-08 18:45:00.000000

"""
from typing import Sequence, Union

from alembic import op, context
import sqlalchemy as sa


revision: str = "d4e7f2a8b1c3"
down_revision: Union[str, Sequence[str], None] = "c2d9e4a1b7f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables() -> set[str]:
    if context.is_offline_mode():
        return set()
    return set(sa.inspect(op.get_bind()).get_table_names())


def _existing_columns(table_name: str) -> set[str]:
    if context.is_offline_mode():
        return set()
    inspector = sa.inspect(op.get_bind())
    if table_name not in inspector.get_table_names():
        return set()
    return {col["name"] for col in inspector.get_columns(table_name)}


def _existing_indexes(table_name: str) -> set[str]:
    if context.is_offline_mode():
        return set()
    inspector = sa.inspect(op.get_bind())
    if table_name not in inspector.get_table_names():
        return set()
    return {idx["name"] for idx in inspector.get_indexes(table_name)}


def _add_column_if_missing(table_name: str, column: sa.Column) -> None:
    if column.name not in _existing_columns(table_name):
        op.add_column(table_name, column)


def _create_index_if_missing(table_name: str, index_name: str, columns: list[str]) -> None:
    if index_name not in _existing_indexes(table_name):
        op.create_index(index_name, table_name, columns, unique=False)


def upgrade() -> None:
    """Safely add durable background jobs, handover snapshots, Ask AI persistence, comments, and performance indexes."""
    existing = _existing_tables()

    # 1. Extend existing tables non-destructively
    _add_column_if_missing("projects", sa.Column("archived_at", sa.DateTime(), nullable=True))
    _create_index_if_missing("projects", op.f("ix_projects_owner_id"), ["owner_id"])
    _create_index_if_missing("projects", op.f("ix_projects_status"), ["status"])
    _create_index_if_missing("projects", op.f("ix_projects_is_demo"), ["is_demo"])

    _add_column_if_missing("documents", sa.Column("category", sa.String(length=80), server_default="general", nullable=False))
    _add_column_if_missing("documents", sa.Column("contributor_id", sa.Integer(), nullable=True))
    _add_column_if_missing("documents", sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    _add_column_if_missing("documents", sa.Column("preview_text", sa.Text(), nullable=True))
    _create_index_if_missing("documents", op.f("ix_documents_processing_status"), ["processing_status"])

    _add_column_if_missing("evidence", sa.Column("flagged", sa.Boolean(), server_default=sa.false(), nullable=False))
    _add_column_if_missing("evidence", sa.Column("flagged_reason", sa.Text(), nullable=True))
    _add_column_if_missing("evidence", sa.Column("flagged_by", sa.Integer(), nullable=True))
    _add_column_if_missing("evidence", sa.Column("verified_by", sa.Integer(), nullable=True))
    _add_column_if_missing("evidence", sa.Column("verified_at", sa.DateTime(), nullable=True))
    _add_column_if_missing("evidence", sa.Column("verification_notes", sa.Text(), nullable=True))
    _create_index_if_missing("evidence", op.f("ix_evidence_verification_status"), ["verification_status"])

    _create_index_if_missing("tasks", op.f("ix_tasks_status"), ["status"])
    _create_index_if_missing("tasks", op.f("ix_tasks_owner"), ["owner"])

    _create_index_if_missing("handover_reports", op.f("ix_handover_reports_status"), ["status"])
    _create_index_if_missing("handover_reports", op.f("ix_handover_reports_departing_employee_id"), ["departing_employee_id"])

    _create_index_if_missing("audit_logs", op.f("ix_audit_logs_action"), ["action"])
    _create_index_if_missing("audit_logs", op.f("ix_audit_logs_created_at"), ["created_at"])

    _add_column_if_missing("conflict_items", sa.Column("assigned_to_user_id", sa.Integer(), nullable=True))
    _add_column_if_missing("conflict_items", sa.Column("assigned_to_name", sa.String(length=100), nullable=True))
    _add_column_if_missing("conflict_items", sa.Column("dismissal_reason", sa.Text(), nullable=True))
    _create_index_if_missing("conflict_items", op.f("ix_conflict_items_resolution_status"), ["resolution_status"])

    _add_column_if_missing("source_connections", sa.Column("encrypted_token", sa.Text(), nullable=True))

    # 2. Create durable background_jobs table
    if "background_jobs" not in existing:
        op.create_table(
            "background_jobs",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=True),
            sa.Column("user_id", sa.Integer(), nullable=True),
            sa.Column("job_type", sa.String(length=60), nullable=False),
            sa.Column("target_id", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(length=40), nullable=False),
            sa.Column("progress_pct", sa.Integer(), nullable=False),
            sa.Column("current_step", sa.String(length=200), nullable=False),
            sa.Column("cancel_requested", sa.Boolean(), nullable=False),
            sa.Column("result_json", sa.JSON(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_background_jobs_id"), "background_jobs", ["id"], unique=False)
        op.create_index(op.f("ix_background_jobs_project_id"), "background_jobs", ["project_id"], unique=False)
        op.create_index(op.f("ix_background_jobs_user_id"), "background_jobs", ["user_id"], unique=False)
        op.create_index(op.f("ix_background_jobs_job_type"), "background_jobs", ["job_type"], unique=False)
        op.create_index(op.f("ix_background_jobs_status"), "background_jobs", ["status"], unique=False)
        op.create_index(op.f("ix_background_jobs_created_at"), "background_jobs", ["created_at"], unique=False)

    # 3. Create handover_snapshots table
    if "handover_snapshots" not in existing:
        op.create_table(
            "handover_snapshots",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("handover_id", sa.Integer(), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("departing_employee_id", sa.Integer(), nullable=False),
            sa.Column("successor_id", sa.Integer(), nullable=True),
            sa.Column("snapshot_reason", sa.String(length=80), nullable=False),
            sa.Column("snapshot_json", sa.JSON(), nullable=False),
            sa.Column("created_by", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["handover_id"], ["employee_handovers.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["departing_employee_id"], ["employee_profiles.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["successor_id"], ["employee_profiles.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_handover_snapshots_id"), "handover_snapshots", ["id"], unique=False)
        op.create_index(op.f("ix_handover_snapshots_handover_id"), "handover_snapshots", ["handover_id"], unique=False)
        op.create_index(op.f("ix_handover_snapshots_project_id"), "handover_snapshots", ["project_id"], unique=False)

    # 4. Create Ask AI persistence tables
    if "ask_ai_conversations" not in existing:
        op.create_table(
            "ask_ai_conversations",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("employee_id", sa.Integer(), nullable=True),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["employee_id"], ["employee_profiles.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_ask_ai_conversations_id"), "ask_ai_conversations", ["id"], unique=False)
        op.create_index(op.f("ix_ask_ai_conversations_project_id"), "ask_ai_conversations", ["project_id"], unique=False)
        op.create_index(op.f("ix_ask_ai_conversations_user_id"), "ask_ai_conversations", ["user_id"], unique=False)

    if "ask_ai_messages" not in existing:
        op.create_table(
            "ask_ai_messages",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("conversation_id", sa.Integer(), nullable=False),
            sa.Column("role", sa.String(length=30), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("provider", sa.String(length=60), nullable=True),
            sa.Column("confidence", sa.String(length=40), nullable=True),
            sa.Column("evidence_citations", sa.JSON(), nullable=True),
            sa.Column("follow_ups", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["conversation_id"], ["ask_ai_conversations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_ask_ai_messages_id"), "ask_ai_messages", ["id"], unique=False)
        op.create_index(op.f("ix_ask_ai_messages_conversation_id"), "ask_ai_messages", ["conversation_id"], unique=False)

    # 5. Create Review & Continuation Task Comment tables
    if "handover_review_comments" not in existing:
        op.create_table(
            "handover_review_comments",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("report_id", sa.Integer(), nullable=False),
            sa.Column("author_id", sa.Integer(), nullable=True),
            sa.Column("author_name", sa.String(length=120), nullable=False),
            sa.Column("comment", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["report_id"], ["handover_reports.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_handover_review_comments_id"), "handover_review_comments", ["id"], unique=False)
        op.create_index(op.f("ix_handover_review_comments_report_id"), "handover_review_comments", ["report_id"], unique=False)

    if "continuation_task_comments" not in existing:
        op.create_table(
            "continuation_task_comments",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("action_id", sa.Integer(), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("author_id", sa.Integer(), nullable=True),
            sa.Column("author_name", sa.String(length=120), nullable=False),
            sa.Column("comment", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["action_id"], ["continuation_action_items.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_continuation_task_comments_id"), "continuation_task_comments", ["id"], unique=False)
        op.create_index(op.f("ix_continuation_task_comments_action_id"), "continuation_task_comments", ["action_id"], unique=False)
        op.create_index(op.f("ix_continuation_task_comments_project_id"), "continuation_task_comments", ["project_id"], unique=False)


def downgrade() -> None:
    """Drop newly added tables on explicit downgrade."""
    existing = _existing_tables()
    for tbl in [
        "continuation_task_comments",
        "handover_review_comments",
        "ask_ai_messages",
        "ask_ai_conversations",
        "handover_snapshots",
        "background_jobs",
    ]:
        if tbl in existing:
            op.drop_table(tbl)
