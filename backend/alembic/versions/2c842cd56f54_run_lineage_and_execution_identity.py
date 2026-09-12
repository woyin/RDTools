"""run lineage and execution identity

Revision ID: 2c842cd56f54
Revises: d072d200fff8
Create Date: 2026-09-13 03:43:38.339457
"""

from alembic import op
import sqlalchemy as sa

import app.core.types


# revision identifiers, used by Alembic.
revision = '2c842cd56f54'
down_revision = 'd072d200fff8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('agent_runs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('work_item_id', app.core.types.GUID(length=32), nullable=True))
        batch_op.add_column(sa.Column('repository_id', app.core.types.GUID(length=32), nullable=True))
        batch_op.add_column(sa.Column('executor_user_id', app.core.types.GUID(length=32), nullable=True))
        batch_op.add_column(sa.Column('input_version', sa.String(length=64), nullable=True))
        # Existing rows are the first attempt of their lineage.
        batch_op.add_column(sa.Column('attempt', sa.Integer(), nullable=False, server_default='1'))
        batch_op.add_column(sa.Column('retry_of', app.core.types.GUID(length=32), nullable=True))
        batch_op.create_index(batch_op.f('ix_agent_runs_repository_id'), ['repository_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_agent_runs_work_item_id'), ['work_item_id'], unique=False)
        batch_op.create_foreign_key(
            'fk_agent_runs_work_item_id', 'work_items', ['work_item_id'], ['id'], ondelete='SET NULL')
        batch_op.create_foreign_key(
            'fk_agent_runs_executor_user_id', 'users', ['executor_user_id'], ['id'], ondelete='SET NULL')
        batch_op.create_foreign_key(
            'fk_agent_runs_repository_id', 'repositories', ['repository_id'], ['id'], ondelete='SET NULL')
        batch_op.create_foreign_key(
            'fk_agent_runs_retry_of', 'agent_runs', ['retry_of'], ['id'], ondelete='SET NULL')

    with op.batch_alter_table('coding_agent_runs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('parent_run_id', app.core.types.GUID(length=32), nullable=True))
        batch_op.create_index(batch_op.f('ix_coding_agent_runs_parent_run_id'), ['parent_run_id'], unique=False)
        batch_op.create_foreign_key(
            'fk_coding_agent_runs_parent_run_id', 'agent_runs', ['parent_run_id'], ['id'], ondelete='SET NULL')
        batch_op.create_foreign_key(
            'fk_coding_agent_runs_repository_id', 'repositories', ['repository_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    with op.batch_alter_table('coding_agent_runs', schema=None) as batch_op:
        batch_op.drop_constraint('fk_coding_agent_runs_repository_id', type_='foreignkey')
        batch_op.drop_constraint('fk_coding_agent_runs_parent_run_id', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_coding_agent_runs_parent_run_id'))
        batch_op.drop_column('parent_run_id')

    with op.batch_alter_table('agent_runs', schema=None) as batch_op:
        batch_op.drop_constraint('fk_agent_runs_retry_of', type_='foreignkey')
        batch_op.drop_constraint('fk_agent_runs_repository_id', type_='foreignkey')
        batch_op.drop_constraint('fk_agent_runs_executor_user_id', type_='foreignkey')
        batch_op.drop_constraint('fk_agent_runs_work_item_id', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_agent_runs_work_item_id'))
        batch_op.drop_index(batch_op.f('ix_agent_runs_repository_id'))
        batch_op.drop_column('retry_of')
        batch_op.drop_column('attempt')
        batch_op.drop_column('input_version')
        batch_op.drop_column('executor_user_id')
        batch_op.drop_column('repository_id')
        batch_op.drop_column('work_item_id')
