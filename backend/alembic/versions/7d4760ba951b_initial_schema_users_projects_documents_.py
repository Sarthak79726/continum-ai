"""Initial schema: Users, Projects, Documents, Knowledge, Evidence, Tasks, Handovers

Revision ID: 7d4760ba951b
Revises: 
Create Date: 2026-11-09 16:40:04.462726

"""
from typing import Sequence, Union

from alembic import op, context
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7d4760ba951b'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables() -> set[str]:
    if context.is_offline_mode():
        return set()
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    """Create initial core tables if they do not already exist."""
    existing = _existing_tables()

    if 'users' not in existing:
        op.create_table(
            'users',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('name', sa.String(length=100), nullable=False),
            sa.Column('email', sa.String(length=120), nullable=False),
            sa.Column('password_hash', sa.String(length=255), nullable=False),
            sa.Column('role', sa.String(length=50), nullable=False),
            sa.Column('is_active', sa.Boolean(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_users_email'), 'users', ['email'], unique=True)
        op.create_index(op.f('ix_users_id'), 'users', ['id'], unique=False)

    if 'projects' not in existing:
        op.create_table(
            'projects',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('name', sa.String(length=150), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('owner_id', sa.Integer(), nullable=False),
            sa.Column('status', sa.String(length=50), nullable=False),
            sa.Column('is_demo', sa.Boolean(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['owner_id'], ['users.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_projects_id'), 'projects', ['id'], unique=False)
        op.create_index(op.f('ix_projects_name'), 'projects', ['name'], unique=False)

    if 'project_memberships' not in existing:
        op.create_table(
            'project_memberships',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('user_id', sa.Integer(), nullable=False),
            sa.Column('role', sa.String(length=50), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
            sa.ForeignKeyConstraint(['user_id'], ['users.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_project_memberships_id'), 'project_memberships', ['id'], unique=False)
        op.create_index(op.f('ix_project_memberships_project_id'), 'project_memberships', ['project_id'], unique=False)
        op.create_index(op.f('ix_project_memberships_user_id'), 'project_memberships', ['user_id'], unique=False)

    if 'documents' not in existing:
        op.create_table(
            'documents',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('uploaded_by', sa.Integer(), nullable=False),
            sa.Column('filename', sa.String(length=255), nullable=False),
            sa.Column('file_type', sa.String(length=20), nullable=False),
            sa.Column('file_size', sa.Integer(), nullable=True),
            sa.Column('storage_path', sa.String(length=500), nullable=False),
            sa.Column('processing_status', sa.String(length=50), nullable=False),
            sa.Column('error_message', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
            sa.ForeignKeyConstraint(['uploaded_by'], ['users.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_documents_id'), 'documents', ['id'], unique=False)
        op.create_index(op.f('ix_documents_project_id'), 'documents', ['project_id'], unique=False)

    if 'document_chunks' not in existing:
        op.create_table(
            'document_chunks',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('document_id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('chunk_index', sa.Integer(), nullable=False),
            sa.Column('page_number', sa.Integer(), nullable=True),
            sa.Column('section_title', sa.String(length=255), nullable=True),
            sa.Column('extracted_text', sa.Text(), nullable=False),
            sa.Column('token_count', sa.Integer(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['document_id'], ['documents.id']),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_document_chunks_document_id'), 'document_chunks', ['document_id'], unique=False)
        op.create_index(op.f('ix_document_chunks_id'), 'document_chunks', ['id'], unique=False)
        op.create_index(op.f('ix_document_chunks_project_id'), 'document_chunks', ['project_id'], unique=False)

    if 'extracted_knowledge' not in existing:
        op.create_table(
            'extracted_knowledge',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('category', sa.String(length=100), nullable=False),
            sa.Column('structured_content', sa.JSON(), nullable=False),
            sa.Column('verification_status', sa.String(length=50), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_extracted_knowledge_id'), 'extracted_knowledge', ['id'], unique=False)
        op.create_index(op.f('ix_extracted_knowledge_project_id'), 'extracted_knowledge', ['project_id'], unique=False)

    if 'evidence' not in existing:
        op.create_table(
            'evidence',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('knowledge_id', sa.Integer(), nullable=True),
            sa.Column('document_id', sa.Integer(), nullable=False),
            sa.Column('chunk_id', sa.Integer(), nullable=True),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('claim_text', sa.Text(), nullable=False),
            sa.Column('source_snippet', sa.Text(), nullable=False),
            sa.Column('page_number', sa.Integer(), nullable=True),
            sa.Column('verification_status', sa.String(length=50), nullable=False),
            sa.Column('quality_label', sa.String(length=50), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['chunk_id'], ['document_chunks.id']),
            sa.ForeignKeyConstraint(['document_id'], ['documents.id']),
            sa.ForeignKeyConstraint(['knowledge_id'], ['extracted_knowledge.id']),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_evidence_document_id'), 'evidence', ['document_id'], unique=False)
        op.create_index(op.f('ix_evidence_id'), 'evidence', ['id'], unique=False)
        op.create_index(op.f('ix_evidence_project_id'), 'evidence', ['project_id'], unique=False)

    if 'tasks' not in existing:
        op.create_table(
            'tasks',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('status', sa.String(length=50), nullable=False),
            sa.Column('priority', sa.String(length=50), nullable=False),
            sa.Column('owner', sa.String(length=100), nullable=True),
            sa.Column('due_date', sa.String(length=50), nullable=True),
            sa.Column('source_reference', sa.String(length=255), nullable=True),
            sa.Column('evidence_id', sa.Integer(), nullable=True),
            sa.Column('is_recommendation', sa.Boolean(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['evidence_id'], ['evidence.id']),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_tasks_id'), 'tasks', ['id'], unique=False)
        op.create_index(op.f('ix_tasks_project_id'), 'tasks', ['project_id'], unique=False)

    if 'decisions' not in existing:
        op.create_table(
            'decisions',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('description', sa.Text(), nullable=False),
            sa.Column('reasoning', sa.Text(), nullable=True),
            sa.Column('date_decided', sa.String(length=50), nullable=True),
            sa.Column('source_reference', sa.String(length=255), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_decisions_id'), 'decisions', ['id'], unique=False)
        op.create_index(op.f('ix_decisions_project_id'), 'decisions', ['project_id'], unique=False)

    if 'dependencies' not in existing:
        op.create_table(
            'dependencies',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('source_title', sa.String(length=255), nullable=False),
            sa.Column('target_title', sa.String(length=255), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('evidence', sa.String(length=255), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_dependencies_id'), 'dependencies', ['id'], unique=False)
        op.create_index(op.f('ix_dependencies_project_id'), 'dependencies', ['project_id'], unique=False)

    if 'risks' not in existing:
        op.create_table(
            'risks',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('description', sa.Text(), nullable=False),
            sa.Column('severity', sa.String(length=50), nullable=False),
            sa.Column('status', sa.String(length=50), nullable=False),
            sa.Column('impact', sa.Text(), nullable=True),
            sa.Column('suggested_resolution', sa.Text(), nullable=True),
            sa.Column('source_reference', sa.String(length=255), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_risks_id'), 'risks', ['id'], unique=False)
        op.create_index(op.f('ix_risks_project_id'), 'risks', ['project_id'], unique=False)

    if 'handover_reports' not in existing:
        op.create_table(
            'handover_reports',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('created_by', sa.Integer(), nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('report_content', sa.JSON(), nullable=False),
            sa.Column('status', sa.String(length=50), nullable=False),
            sa.Column('version', sa.Integer(), nullable=False),
            sa.Column('view_mode', sa.String(length=50), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['created_by'], ['users.id']),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_handover_reports_id'), 'handover_reports', ['id'], unique=False)
        op.create_index(op.f('ix_handover_reports_project_id'), 'handover_reports', ['project_id'], unique=False)

    if 'reviews' not in existing:
        op.create_table(
            'reviews',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('report_id', sa.Integer(), nullable=False),
            sa.Column('reviewer_id', sa.Integer(), nullable=False),
            sa.Column('action', sa.String(length=50), nullable=False),
            sa.Column('comments', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['report_id'], ['handover_reports.id']),
            sa.ForeignKeyConstraint(['reviewer_id'], ['users.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_reviews_id'), 'reviews', ['id'], unique=False)
        op.create_index(op.f('ix_reviews_report_id'), 'reviews', ['report_id'], unique=False)

    if 'audit_logs' not in existing:
        op.create_table(
            'audit_logs',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('user_id', sa.Integer(), nullable=True),
            sa.Column('project_id', sa.Integer(), nullable=True),
            sa.Column('action', sa.String(length=100), nullable=False),
            sa.Column('details', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['user_id'], ['users.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_audit_logs_id'), 'audit_logs', ['id'], unique=False)
        op.create_index(op.f('ix_audit_logs_project_id'), 'audit_logs', ['project_id'], unique=False)


def downgrade() -> None:
    """Drop initial core tables."""
    for table in [
        'audit_logs', 'reviews', 'handover_reports', 'risks', 'dependencies',
        'decisions', 'tasks', 'evidence', 'extracted_knowledge', 'document_chunks',
        'documents', 'project_memberships', 'projects', 'users',
    ]:
        op.drop_table(table)
