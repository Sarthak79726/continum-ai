"""fix_evidence_chunk_fk_constraints

Revision ID: e9a4c2d1f8b0
Revises: d4e7f2a8b1c3
Create Date: 2026-12-11 12:05:00.000000

Safely aligns nullable pointer foreign keys on PostgreSQL:
- evidence.chunk_id -> document_chunks.id ON DELETE SET NULL
- evidence.knowledge_id -> extracted_knowledge.id ON DELETE SET NULL
- tasks.evidence_id -> evidence.id ON DELETE SET NULL

This preserves all existing rows and supports non-destructive chunk/document/project
deletion without blindly cascading every relationship.
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


revision: str = "e9a4c2d1f8b0"
down_revision: Union[str, Sequence[str], None] = "d4e7f2a8b1c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _replace_fk_postgres(
    table_name: str,
    constrained_cols: list[str],
    referred_table: str,
    referred_cols: list[str],
    default_name: str,
    ondelete: str,
) -> None:
    if context.is_offline_mode():
        op.execute(f'ALTER TABLE "{table_name}" DROP CONSTRAINT IF EXISTS "{default_name}"')
        op.create_foreign_key(
            default_name,
            table_name,
            referred_table,
            constrained_cols,
            referred_cols,
            ondelete=ondelete,
        )
        return

    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    inspector = sa.inspect(bind)
    if table_name not in inspector.get_table_names():
        return

    existing_fks = inspector.get_foreign_keys(table_name)
    matched_name = None
    for fk in existing_fks:
        if fk.get("referred_table") == referred_table and fk.get("constrained_columns") == constrained_cols:
            matched_name = fk.get("name")
            if (fk.get("options") or {}).get("ondelete", "").upper() == ondelete.upper():
                return
            break

    if matched_name:
        op.drop_constraint(matched_name, table_name, type_="foreignkey")
    op.create_foreign_key(
        matched_name or default_name,
        table_name,
        referred_table,
        constrained_cols,
        referred_cols,
        ondelete=ondelete,
    )


def upgrade() -> None:
    if context.is_offline_mode():
        bind_dialect = context.get_context().dialect.name
        if bind_dialect != "postgresql":
            return
    else:
        if op.get_bind().dialect.name != "postgresql":
            return

    _replace_fk_postgres(
        "evidence",
        ["chunk_id"],
        "document_chunks",
        ["id"],
        "evidence_chunk_id_fkey",
        "SET NULL",
    )
    _replace_fk_postgres(
        "evidence",
        ["knowledge_id"],
        "extracted_knowledge",
        ["id"],
        "evidence_knowledge_id_fkey",
        "SET NULL",
    )
    _replace_fk_postgres(
        "tasks",
        ["evidence_id"],
        "evidence",
        ["id"],
        "tasks_evidence_id_fkey",
        "SET NULL",
    )


def downgrade() -> None:
    if context.is_offline_mode():
        bind_dialect = context.get_context().dialect.name
        if bind_dialect != "postgresql":
            return
    else:
        if op.get_bind().dialect.name != "postgresql":
            return

    _replace_fk_postgres(
        "tasks",
        ["evidence_id"],
        "evidence",
        ["id"],
        "tasks_evidence_id_fkey",
        "NO ACTION",
    )
    _replace_fk_postgres(
        "evidence",
        ["knowledge_id"],
        "extracted_knowledge",
        ["id"],
        "evidence_knowledge_id_fkey",
        "NO ACTION",
    )
    _replace_fk_postgres(
        "evidence",
        ["chunk_id"],
        "document_chunks",
        ["id"],
        "evidence_chunk_id_fkey",
        "NO ACTION",
    )
