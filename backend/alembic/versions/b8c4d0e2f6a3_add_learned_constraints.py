"""add learned constraints table

Revision ID: b8c4d0e2f6a3
Revises: a7b3c9d1e5f2
Create Date: 2026-09-25 10:30:00.000000
"""

from alembic import op
import sqlalchemy as sa
import app.core.types

# revision identifiers, used by Alembic.
revision = 'b8c4d0e2f6a3'
down_revision = 'a7b3c9d1e5f2'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'project_learned_constraints',
        sa.Column('id', app.core.types.GUID(), nullable=False),
        sa.Column('project_id', app.core.types.GUID(), nullable=False),
        sa.Column('category', sa.String(length=50), nullable=False),
        sa.Column('constraint_text', sa.Text(), nullable=False),
        sa.Column('anti_pattern_example', sa.Text(), nullable=True),
        sa.Column('source_work_item_id', app.core.types.GUID(), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='active'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_work_item_id'], ['work_items.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_learned_constraints_project_status',
        'project_learned_constraints',
        ['project_id', 'status'],
    )


def downgrade() -> None:
    op.drop_index(
        'ix_learned_constraints_project_status',
        table_name='project_learned_constraints',
    )
    op.drop_table('project_learned_constraints')
