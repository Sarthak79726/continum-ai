"""add_employee_passport_and_code_intelligence_models

Revision ID: a88c7493bfa0
Revises: 7d4760ba951b
Create Date: 2026-11-11 02:12:31.989935

"""
from typing import Sequence, Union

from alembic import op, context
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a88c7493bfa0'
down_revision: Union[str, Sequence[str], None] = '7d4760ba951b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables() -> set[str]:
    if context.is_offline_mode():
        return set()
    return set(sa.inspect(op.get_bind()).get_table_names())


def _existing_columns(table_name: str) -> set[str]:
    if context.is_offline_mode():
        return set()
    return {col['name'] for col in sa.inspect(op.get_bind()).get_columns(table_name)}


def upgrade() -> None:
    """Upgrade schema with Employee Knowledge Passport tables and handover columns."""
    existing = _existing_tables()

    if 'handover_reports' in existing or context.is_offline_mode():
        existing_cols = _existing_columns('handover_reports')
        cols_to_add = [
            ('departing_employee_id', sa.Column('departing_employee_id', sa.Integer(), nullable=True)),
            ('successor_id', sa.Column('successor_id', sa.Integer(), nullable=True)),
            ('lifecycle_status', sa.Column('lifecycle_status', sa.String(length=50), server_default='ACTIVE', nullable=False)),
            ('acknowledged_at', sa.Column('acknowledged_at', sa.DateTime(), nullable=True)),
            ('acknowledgement_notes', sa.Column('acknowledgement_notes', sa.Text(), nullable=True)),
        ]
        missing_cols = [(name, col) for name, col in cols_to_add if name not in existing_cols]
        if missing_cols:
            with op.batch_alter_table('handover_reports', schema=None) as batch_op:
                for _, col in missing_cols:
                    batch_op.add_column(col)

    if 'employee_profiles' not in existing:
        op.create_table(
            'employee_profiles',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('user_id', sa.Integer(), nullable=True),
            sa.Column('name', sa.String(length=100), nullable=False),
            sa.Column('employee_id_code', sa.String(length=50), nullable=True),
            sa.Column('role_title', sa.String(length=100), nullable=False),
            sa.Column('department', sa.String(length=100), nullable=True),
            sa.Column('responsibilities', sa.JSON(), nullable=True),
            sa.Column('date_joined', sa.String(length=50), nullable=True),
            sa.Column('handover_initiation_date', sa.String(length=50), nullable=True),
            sa.Column('assigned_successor_id', sa.Integer(), nullable=True),
            sa.Column('handover_status', sa.String(length=50), nullable=False),
            sa.Column('last_activity_date', sa.String(length=50), nullable=True),
            sa.Column('contribution_summary', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['assigned_successor_id'], ['employee_profiles.id']),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['user_id'], ['users.id']),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_employee_profiles_id'), 'employee_profiles', ['id'], unique=False)
        op.create_index(op.f('ix_employee_profiles_project_id'), 'employee_profiles', ['project_id'], unique=False)

    if 'commit_records' not in existing:
        op.create_table(
            'commit_records',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('employee_id', sa.Integer(), nullable=False),
            sa.Column('commit_hash', sa.String(length=64), nullable=False),
            sa.Column('message', sa.Text(), nullable=False),
            sa.Column('branch', sa.String(length=100), nullable=True),
            sa.Column('changed_files', sa.JSON(), nullable=True),
            sa.Column('insertions', sa.Integer(), nullable=True),
            sa.Column('deletions', sa.Integer(), nullable=True),
            sa.Column('is_merged', sa.Boolean(), nullable=True),
            sa.Column('has_tests', sa.Boolean(), nullable=True),
            sa.Column('affected_modules', sa.JSON(), nullable=True),
            sa.Column('timestamp', sa.String(length=50), nullable=True),
            sa.Column('source_url', sa.String(length=500), nullable=True),
            sa.ForeignKeyConstraint(['employee_id'], ['employee_profiles.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_commit_records_commit_hash'), 'commit_records', ['commit_hash'], unique=False)
        op.create_index(op.f('ix_commit_records_employee_id'), 'commit_records', ['employee_id'], unique=False)
        op.create_index(op.f('ix_commit_records_id'), 'commit_records', ['id'], unique=False)
        op.create_index(op.f('ix_commit_records_project_id'), 'commit_records', ['project_id'], unique=False)

    if 'pull_request_records' not in existing:
        op.create_table(
            'pull_request_records',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('employee_id', sa.Integer(), nullable=False),
            sa.Column('pr_number', sa.Integer(), nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('source_branch', sa.String(length=100), nullable=False),
            sa.Column('target_branch', sa.String(length=100), nullable=True),
            sa.Column('is_merged', sa.Boolean(), nullable=True),
            sa.Column('has_tests', sa.Boolean(), nullable=True),
            sa.Column('open_review_comments', sa.Integer(), nullable=True),
            sa.Column('review_notes', sa.Text(), nullable=True),
            sa.Column('timestamp', sa.String(length=50), nullable=True),
            sa.Column('source_url', sa.String(length=500), nullable=True),
            sa.ForeignKeyConstraint(['employee_id'], ['employee_profiles.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_pull_request_records_employee_id'), 'pull_request_records', ['employee_id'], unique=False)
        op.create_index(op.f('ix_pull_request_records_id'), 'pull_request_records', ['id'], unique=False)
        op.create_index(op.f('ix_pull_request_records_project_id'), 'pull_request_records', ['project_id'], unique=False)

    if 'api_endpoint_records' not in existing:
        op.create_table(
            'api_endpoint_records',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('employee_id', sa.Integer(), nullable=True),
            sa.Column('method', sa.String(length=10), nullable=False),
            sa.Column('endpoint_path', sa.String(length=255), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('backend_module', sa.String(length=100), nullable=False),
            sa.Column('request_params', sa.JSON(), nullable=True),
            sa.Column('request_body', sa.JSON(), nullable=True),
            sa.Column('response_structure', sa.JSON(), nullable=True),
            sa.Column('auth_required', sa.Boolean(), nullable=True),
            sa.Column('permissions_required', sa.String(length=100), nullable=True),
            sa.Column('database_tables', sa.JSON(), nullable=True),
            sa.Column('frontend_callers', sa.JSON(), nullable=True),
            sa.Column('test_coverage_status', sa.String(length=50), nullable=True),
            sa.Column('implementation_status', sa.String(length=50), nullable=True),
            sa.Column('source_reference', sa.String(length=255), nullable=True),
            sa.Column('last_modified', sa.String(length=50), nullable=True),
            sa.ForeignKeyConstraint(['employee_id'], ['employee_profiles.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_api_endpoint_records_employee_id'), 'api_endpoint_records', ['employee_id'], unique=False)
        op.create_index(op.f('ix_api_endpoint_records_id'), 'api_endpoint_records', ['id'], unique=False)
        op.create_index(op.f('ix_api_endpoint_records_project_id'), 'api_endpoint_records', ['project_id'], unique=False)

    if 'database_schema_records' not in existing:
        op.create_table(
            'database_schema_records',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('employee_id', sa.Integer(), nullable=True),
            sa.Column('model_name', sa.String(length=100), nullable=False),
            sa.Column('table_name', sa.String(length=100), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('columns', sa.JSON(), nullable=True),
            sa.Column('relationships', sa.JSON(), nullable=True),
            sa.Column('foreign_keys', sa.JSON(), nullable=True),
            sa.Column('indexes', sa.JSON(), nullable=True),
            sa.Column('migration_script', sa.String(length=100), nullable=True),
            sa.Column('is_pending', sa.Boolean(), nullable=True),
            sa.Column('dependent_modules', sa.JSON(), nullable=True),
            sa.ForeignKeyConstraint(['employee_id'], ['employee_profiles.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_database_schema_records_employee_id'), 'database_schema_records', ['employee_id'], unique=False)
        op.create_index(op.f('ix_database_schema_records_id'), 'database_schema_records', ['id'], unique=False)
        op.create_index(op.f('ix_database_schema_records_project_id'), 'database_schema_records', ['project_id'], unique=False)

    if 'bug_debt_items' not in existing:
        op.create_table(
            'bug_debt_items',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('employee_id', sa.Integer(), nullable=True),
            sa.Column('issue_code', sa.String(length=50), nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('description', sa.Text(), nullable=False),
            sa.Column('classification', sa.String(length=50), nullable=False),
            sa.Column('severity', sa.String(length=50), nullable=False),
            sa.Column('priority', sa.String(length=50), nullable=False),
            sa.Column('affected_module', sa.String(length=100), nullable=False),
            sa.Column('file_path', sa.String(length=255), nullable=True),
            sa.Column('line_number', sa.Integer(), nullable=True),
            sa.Column('evidence_snippet', sa.Text(), nullable=True),
            sa.Column('investigation_performed', sa.Text(), nullable=True),
            sa.Column('fixes_attempted', sa.Text(), nullable=True),
            sa.Column('why_unresolved', sa.Text(), nullable=True),
            sa.Column('recommended_next_action', sa.Text(), nullable=True),
            sa.Column('confidence_level', sa.String(length=50), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['employee_id'], ['employee_profiles.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_bug_debt_items_employee_id'), 'bug_debt_items', ['employee_id'], unique=False)
        op.create_index(op.f('ix_bug_debt_items_id'), 'bug_debt_items', ['id'], unique=False)
        op.create_index(op.f('ix_bug_debt_items_project_id'), 'bug_debt_items', ['project_id'], unique=False)

    if 'blocker_items' not in existing:
        op.create_table(
            'blocker_items',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('employee_id', sa.Integer(), nullable=True),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('description', sa.Text(), nullable=False),
            sa.Column('failed_attempts', sa.Text(), nullable=True),
            sa.Column('external_dependency', sa.Text(), nullable=True),
            sa.Column('required_assistance', sa.Text(), nullable=True),
            sa.Column('status', sa.String(length=50), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['employee_id'], ['employee_profiles.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_blocker_items_employee_id'), 'blocker_items', ['employee_id'], unique=False)
        op.create_index(op.f('ix_blocker_items_id'), 'blocker_items', ['id'], unique=False)
        op.create_index(op.f('ix_blocker_items_project_id'), 'blocker_items', ['project_id'], unique=False)

    if 'knowledge_gap_items' not in existing:
        op.create_table(
            'knowledge_gap_items',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('employee_id', sa.Integer(), nullable=True),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('category', sa.String(length=50), nullable=False),
            sa.Column('description', sa.Text(), nullable=False),
            sa.Column('affected_component', sa.String(length=100), nullable=True),
            sa.Column('severity', sa.String(length=50), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['employee_id'], ['employee_profiles.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_knowledge_gap_items_employee_id'), 'knowledge_gap_items', ['employee_id'], unique=False)
        op.create_index(op.f('ix_knowledge_gap_items_id'), 'knowledge_gap_items', ['id'], unique=False)
        op.create_index(op.f('ix_knowledge_gap_items_project_id'), 'knowledge_gap_items', ['project_id'], unique=False)

    if 'work_timeline_events' not in existing:
        op.create_table(
            'work_timeline_events',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('employee_id', sa.Integer(), nullable=False),
            sa.Column('timestamp', sa.String(length=50), nullable=False),
            sa.Column('event_type', sa.String(length=50), nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('source_reference', sa.String(length=255), nullable=True),
            sa.Column('verification_status', sa.String(length=50), nullable=True),
            sa.Column('source_url', sa.String(length=500), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['employee_id'], ['employee_profiles.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_work_timeline_events_employee_id'), 'work_timeline_events', ['employee_id'], unique=False)
        op.create_index(op.f('ix_work_timeline_events_id'), 'work_timeline_events', ['id'], unique=False)
        op.create_index(op.f('ix_work_timeline_events_project_id'), 'work_timeline_events', ['project_id'], unique=False)

    if 'continuation_action_items' not in existing:
        op.create_table(
            'continuation_action_items',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('departing_employee_id', sa.Integer(), nullable=True),
            sa.Column('successor_id', sa.Integer(), nullable=True),
            sa.Column('phase', sa.String(length=50), nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('priority', sa.String(length=50), nullable=False),
            sa.Column('is_completed', sa.Boolean(), nullable=True),
            sa.Column('completed_at', sa.DateTime(), nullable=True),
            sa.Column('notes', sa.Text(), nullable=True),
            sa.Column('relevant_files', sa.JSON(), nullable=True),
            sa.Column('evidence_snippet', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['departing_employee_id'], ['employee_profiles.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['successor_id'], ['employee_profiles.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_continuation_action_items_departing_employee_id'), 'continuation_action_items', ['departing_employee_id'], unique=False)
        op.create_index(op.f('ix_continuation_action_items_id'), 'continuation_action_items', ['id'], unique=False)
        op.create_index(op.f('ix_continuation_action_items_project_id'), 'continuation_action_items', ['project_id'], unique=False)
        op.create_index(op.f('ix_continuation_action_items_successor_id'), 'continuation_action_items', ['successor_id'], unique=False)

    if 'conflict_items' not in existing:
        op.create_table(
            'conflict_items',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('title', sa.String(length=255), nullable=False),
            sa.Column('statement_a', sa.Text(), nullable=False),
            sa.Column('source_a', sa.String(length=255), nullable=False),
            sa.Column('statement_b', sa.Text(), nullable=False),
            sa.Column('source_b', sa.String(length=255), nullable=False),
            sa.Column('conflict_type', sa.String(length=50), nullable=True),
            sa.Column('resolution_status', sa.String(length=50), nullable=True),
            sa.Column('resolved_by', sa.String(length=100), nullable=True),
            sa.Column('resolution_notes', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_conflict_items_id'), 'conflict_items', ['id'], unique=False)
        op.create_index(op.f('ix_conflict_items_project_id'), 'conflict_items', ['project_id'], unique=False)

    if 'source_connections' not in existing:
        op.create_table(
            'source_connections',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('project_id', sa.Integer(), nullable=False),
            sa.Column('source_type', sa.String(length=50), nullable=False),
            sa.Column('connection_name', sa.String(length=150), nullable=False),
            sa.Column('repository_url', sa.String(length=500), nullable=True),
            sa.Column('branch', sa.String(length=100), nullable=True),
            sa.Column('auth_token_preview', sa.String(length=50), nullable=True),
            sa.Column('sync_status', sa.String(length=50), nullable=True),
            sa.Column('last_synced_at', sa.DateTime(), nullable=True),
            sa.Column('metadata_json', sa.JSON(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index(op.f('ix_source_connections_id'), 'source_connections', ['id'], unique=False)
        op.create_index(op.f('ix_source_connections_project_id'), 'source_connections', ['project_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    for table in [
        'source_connections', 'conflict_items', 'continuation_action_items',
        'work_timeline_events', 'knowledge_gap_items', 'blocker_items',
        'bug_debt_items', 'database_schema_records', 'api_endpoint_records',
        'pull_request_records', 'commit_records', 'employee_profiles',
    ]:
        op.drop_table(table)

    with op.batch_alter_table('handover_reports', schema=None) as batch_op:
        batch_op.drop_column('acknowledgement_notes')
        batch_op.drop_column('acknowledged_at')
        batch_op.drop_column('lifecycle_status')
        batch_op.drop_column('successor_id')
        batch_op.drop_column('departing_employee_id')
