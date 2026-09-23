"""add executor capacities table

Revision ID: 7c88e99a1b2c
Revises: b59503809e3b
Create Date: 2026-09-23 07:50:00.000000
"""

from alembic import op
import sqlalchemy as sa
import app.core.types

# revision identifiers, used by Alembic.
revision = '7c88e99a1b2c'
down_revision = 'b59503809e3b'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'executor_capacities',
        sa.Column('id', app.core.types.GUID(), nullable=False),
        sa.Column('project_id', app.core.types.GUID(), nullable=False),
        sa.Column('sprint_id', app.core.types.GUID(), nullable=True),
        sa.Column('user_id', app.core.types.GUID(), nullable=False),
        sa.Column('capacity_kind', sa.String(length=50), nullable=False),
        sa.Column('available_hours_per_day', sa.Float(), nullable=True),
        sa.Column('max_review_slots', sa.Integer(), nullable=True),
        sa.Column('max_concurrency', sa.Integer(), nullable=True),
        sa.Column('token_budget', sa.Integer(), nullable=True),
        sa.Column('timeout_seconds_budget', sa.Integer(), nullable=True),
        sa.Column('revision', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['sprint_id'], ['sprints.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_executor_capacities_project_id', 'executor_capacities', ['project_id'])
    op.create_index('ix_executor_capacities_sprint_id', 'executor_capacities', ['sprint_id'])
    op.create_index('ix_executor_capacities_user_id', 'executor_capacities', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_executor_capacities_user_id', table_name='executor_capacities')
    op.drop_index('ix_executor_capacities_sprint_id', table_name='executor_capacities')
    op.drop_index('ix_executor_capacities_project_id', table_name='executor_capacities')
    op.drop_table('executor_capacities')
