"""add executable specs table

Revision ID: a7b3c9d1e5f2
Revises: 9e00a12c4b5e
Create Date: 2026-09-25 10:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
import app.core.types

# revision identifiers, used by Alembic.
revision = 'a7b3c9d1e5f2'
down_revision = '9e00a12c4b5e'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'executable_specs',
        sa.Column('id', app.core.types.GUID(), nullable=False),
        sa.Column('work_item_id', app.core.types.GUID(), nullable=False),
        sa.Column('rule_id', app.core.types.GUID(), nullable=False),
        sa.Column('given_clause', sa.String(length=500), nullable=False),
        sa.Column('when_clause', sa.String(length=500), nullable=False),
        sa.Column('then_clause', sa.String(length=500), nullable=False),
        sa.Column('assertion_type', sa.String(length=50), nullable=False),
        sa.Column('assertion_payload', sa.JSON(), nullable=True),
        sa.Column('auto_verifiable', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='unverified'),
        sa.Column('last_verified_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['work_item_id'], ['work_items.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_executable_specs_work_item', 'executable_specs', ['work_item_id', 'created_at'])
    op.create_index('uq_executable_specs_rule_id', 'executable_specs', ['rule_id'], unique=True)


def downgrade() -> None:
    op.drop_index('uq_executable_specs_rule_id', table_name='executable_specs')
    op.drop_index('ix_executable_specs_work_item', table_name='executable_specs')
    op.drop_table('executable_specs')
