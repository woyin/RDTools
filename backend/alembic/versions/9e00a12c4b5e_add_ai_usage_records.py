"""add ai usage records table

Revision ID: 9e00a12c4b5e
Revises: 8d99f01b3a4d
Create Date: 2026-09-23 08:15:00.000000
"""

from alembic import op
import sqlalchemy as sa
import app.core.types

# revision identifiers, used by Alembic.
revision = '9e00a12c4b5e'
down_revision = '8d99f01b3a4d'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'ai_usage_records',
        sa.Column('id', app.core.types.GUID(), nullable=False),
        sa.Column('call_id', sa.String(length=255), nullable=False),
        sa.Column('project_id', app.core.types.GUID(), nullable=False),
        sa.Column('user_id', app.core.types.GUID(), nullable=True),
        sa.Column('task_type', sa.String(length=50), nullable=False),
        sa.Column('subject_id', sa.String(length=255), nullable=True),
        sa.Column('run_id', app.core.types.GUID(), nullable=True),
        sa.Column('draft_id', app.core.types.GUID(), nullable=True),
        sa.Column('provider', sa.String(length=50), nullable=False),
        sa.Column('model', sa.String(length=100), nullable=False),
        sa.Column('prompt_version', sa.String(length=50), nullable=True),
        sa.Column('prompt_tokens', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('completion_tokens', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('cached_tokens', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('total_tokens', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('latency_ms', sa.Integer(), nullable=True),
        sa.Column('pricing_version', sa.String(length=50), nullable=False, server_default='2026-q1'),
        sa.Column('cost_usd', sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column('measurement_status', sa.String(length=50), nullable=False, server_default='measured'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_ai_usage_records_call_id', 'ai_usage_records', ['call_id'], unique=True)
    op.create_index('ix_ai_usage_records_subject_id', 'ai_usage_records', ['subject_id'])
    op.create_index('ix_ai_usage_records_project_id', 'ai_usage_records', ['project_id'])
    op.create_index('ix_ai_usage_records_user_id', 'ai_usage_records', ['user_id'])
    op.create_index('ix_ai_usage_records_task_type', 'ai_usage_records', ['task_type'])
    op.create_index('ix_ai_usage_records_run_id', 'ai_usage_records', ['run_id'])
    op.create_index('ix_ai_usage_records_draft_id', 'ai_usage_records', ['draft_id'])


def downgrade() -> None:
    op.drop_index('ix_ai_usage_records_subject_id', table_name='ai_usage_records')
    op.drop_index('ix_ai_usage_records_draft_id', table_name='ai_usage_records')
    op.drop_index('ix_ai_usage_records_run_id', table_name='ai_usage_records')
    op.drop_index('ix_ai_usage_records_task_type', table_name='ai_usage_records')
    op.drop_index('ix_ai_usage_records_user_id', table_name='ai_usage_records')
    op.drop_index('ix_ai_usage_records_project_id', table_name='ai_usage_records')
    op.drop_index('ix_ai_usage_records_call_id', table_name='ai_usage_records')
    op.drop_table('ai_usage_records')
