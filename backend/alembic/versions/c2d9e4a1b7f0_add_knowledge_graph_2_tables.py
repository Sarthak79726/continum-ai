"""add_knowledge_graph_2_tables

Revision ID: c2d9e4a1b7f0
Revises: f4b8c1d2e3a4
Create Date: 2026-12-08 16:30:00.000000

"""
from typing import Sequence, Union

from alembic import op, context
import sqlalchemy as sa


revision: str = "c2d9e4a1b7f0"
down_revision: Union[str, Sequence[str], None] = "f4b8c1d2e3a4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables() -> set[str]:
    if context.is_offline_mode():
        return set()
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    """Create persistent Knowledge Graph 2.0 node and edge tables safely if absent."""
    existing = _existing_tables()

    if "knowledge_graph_nodes" not in existing:
        op.create_table(
            "knowledge_graph_nodes",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("node_key", sa.String(length=180), nullable=False),
            sa.Column("node_type", sa.String(length=60), nullable=False),
            sa.Column("display_name", sa.String(length=255), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("confidence", sa.String(length=40), nullable=False),
            sa.Column("status", sa.String(length=60), nullable=True),
            sa.Column("severity", sa.String(length=40), nullable=True),
            sa.Column("parent_key", sa.String(length=180), nullable=True),
            sa.Column("source_url", sa.String(length=500), nullable=True),
            sa.Column("evidence_refs", sa.JSON(), nullable=True),
            sa.Column("metadata_json", sa.JSON(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("project_id", "node_key", name="uq_kg_node_project_key"),
        )
        op.create_index(op.f("ix_knowledge_graph_nodes_id"), "knowledge_graph_nodes", ["id"], unique=False)
        op.create_index(op.f("ix_knowledge_graph_nodes_project_id"), "knowledge_graph_nodes", ["project_id"], unique=False)
        op.create_index(op.f("ix_knowledge_graph_nodes_node_key"), "knowledge_graph_nodes", ["node_key"], unique=False)
        op.create_index(op.f("ix_knowledge_graph_nodes_node_type"), "knowledge_graph_nodes", ["node_type"], unique=False)
        op.create_index(op.f("ix_knowledge_graph_nodes_parent_key"), "knowledge_graph_nodes", ["parent_key"], unique=False)

    if "knowledge_graph_edges" not in existing:
        op.create_table(
            "knowledge_graph_edges",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("project_id", sa.Integer(), nullable=False),
            sa.Column("edge_key", sa.String(length=255), nullable=False),
            sa.Column("source_key", sa.String(length=180), nullable=False),
            sa.Column("target_key", sa.String(length=180), nullable=False),
            sa.Column("relationship_type", sa.String(length=80), nullable=False),
            sa.Column("label", sa.String(length=160), nullable=True),
            sa.Column("confidence", sa.String(length=40), nullable=False),
            sa.Column("evidence", sa.Text(), nullable=True),
            sa.Column("metadata_json", sa.JSON(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("project_id", "edge_key", name="uq_kg_edge_project_key"),
        )
        op.create_index(op.f("ix_knowledge_graph_edges_id"), "knowledge_graph_edges", ["id"], unique=False)
        op.create_index(op.f("ix_knowledge_graph_edges_project_id"), "knowledge_graph_edges", ["project_id"], unique=False)
        op.create_index(op.f("ix_knowledge_graph_edges_edge_key"), "knowledge_graph_edges", ["edge_key"], unique=False)
        op.create_index(op.f("ix_knowledge_graph_edges_source_key"), "knowledge_graph_edges", ["source_key"], unique=False)
        op.create_index(op.f("ix_knowledge_graph_edges_target_key"), "knowledge_graph_edges", ["target_key"], unique=False)
        op.create_index(op.f("ix_knowledge_graph_edges_relationship_type"), "knowledge_graph_edges", ["relationship_type"], unique=False)


def downgrade() -> None:
    """Drop Knowledge Graph 2.0 tables on explicit downgrade."""
    existing = _existing_tables()
    if "knowledge_graph_edges" in existing:
        op.drop_index(op.f("ix_knowledge_graph_edges_relationship_type"), table_name="knowledge_graph_edges")
        op.drop_index(op.f("ix_knowledge_graph_edges_target_key"), table_name="knowledge_graph_edges")
        op.drop_index(op.f("ix_knowledge_graph_edges_source_key"), table_name="knowledge_graph_edges")
        op.drop_index(op.f("ix_knowledge_graph_edges_edge_key"), table_name="knowledge_graph_edges")
        op.drop_index(op.f("ix_knowledge_graph_edges_project_id"), table_name="knowledge_graph_edges")
        op.drop_index(op.f("ix_knowledge_graph_edges_id"), table_name="knowledge_graph_edges")
        op.drop_table("knowledge_graph_edges")

    if "knowledge_graph_nodes" in existing:
        op.drop_index(op.f("ix_knowledge_graph_nodes_parent_key"), table_name="knowledge_graph_nodes")
        op.drop_index(op.f("ix_knowledge_graph_nodes_node_type"), table_name="knowledge_graph_nodes")
        op.drop_index(op.f("ix_knowledge_graph_nodes_node_key"), table_name="knowledge_graph_nodes")
        op.drop_index(op.f("ix_knowledge_graph_nodes_project_id"), table_name="knowledge_graph_nodes")
        op.drop_index(op.f("ix_knowledge_graph_nodes_id"), table_name="knowledge_graph_nodes")
        op.drop_table("knowledge_graph_nodes")
