"""test draft versioning and adoption receipts

Revision ID: d072d200fff8
Revises: 20260902_0023
Create Date: 2026-09-13 00:31:22.462138
"""

from alembic import op
import sqlalchemy as sa

import app.core.types


# revision identifiers, used by Alembic.
revision = 'd072d200fff8'
down_revision = '20260902_0023'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('draft_adoptions',
    sa.Column('draft_id', app.core.types.GUID(length=32), nullable=False),
    sa.Column('operation_id', sa.String(length=100), nullable=True),
    sa.Column('request_hash', sa.String(length=64), nullable=True),
    sa.Column('decision', sa.Boolean(), nullable=False),
    sa.Column('decided_by', app.core.types.GUID(length=32), nullable=False),
    sa.Column('created_case_ids', sa.JSON(), nullable=True),
    sa.Column('feedback', sa.Text(), nullable=True),
    sa.Column('id', app.core.types.GUID(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['decided_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['draft_id'], ['test_case_drafts.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('draft_id', 'operation_id', name='uq_draft_operation')
    )
    with op.batch_alter_table('draft_adoptions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_draft_adoptions_draft_id'), ['draft_id'], unique=False)

    # Server defaults keep pre-versioning draft rows readable; existing rows
    # keep NULL provenance, which the application reports as "unknown".
    with op.batch_alter_table('test_case_drafts', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('revision', sa.Integer(), nullable=False, server_default='1')
        )
        batch_op.add_column(sa.Column('original_payload', sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column('source_revision', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('source_hash', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('generation_mode', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('generation_model', sa.String(length=100), nullable=True))
        batch_op.add_column(
            sa.Column('prompt_version', sa.String(length=50), nullable=False,
                      server_default='unknown')
        )


def downgrade() -> None:
    with op.batch_alter_table('test_case_drafts', schema=None) as batch_op:
        batch_op.drop_column('prompt_version')
        batch_op.drop_column('generation_model')
        batch_op.drop_column('generation_mode')
        batch_op.drop_column('source_hash')
        batch_op.drop_column('source_revision')
        batch_op.drop_column('original_payload')
        batch_op.drop_column('revision')

    with op.batch_alter_table('draft_adoptions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_draft_adoptions_draft_id'))

    op.drop_table('draft_adoptions')
