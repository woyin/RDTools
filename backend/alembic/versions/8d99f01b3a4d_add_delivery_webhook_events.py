"""add delivery webhook events table

Revision ID: 8d99f01b3a4d
Revises: 7c88e99a1b2c
Create Date: 2026-09-23 08:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
import app.core.types

# revision identifiers, used by Alembic.
revision = '8d99f01b3a4d'
down_revision = '7c88e99a1b2c'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'delivery_webhook_events',
        sa.Column('id', app.core.types.GUID(), nullable=False),
        sa.Column('integration_id', app.core.types.GUID(), nullable=False),
        sa.Column('provider', sa.String(length=50), nullable=False),
        sa.Column('delivery_id', sa.String(length=255), nullable=False),
        sa.Column('event_type', sa.String(length=100), nullable=False),
        sa.Column('payload_hash', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=50), nullable=False, server_default='processed'),
        sa.Column('error_detail', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['integration_id'], ['integrations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('integration_id', 'delivery_id', name='uq_delivery_webhook_events_id'),
    )
    op.create_index('ix_delivery_webhook_events_integration_id', 'delivery_webhook_events', ['integration_id'])
    op.create_index('ix_delivery_webhook_events_delivery_id', 'delivery_webhook_events', ['delivery_id'])


def downgrade() -> None:
    op.drop_index('ix_delivery_webhook_events_delivery_id', table_name='delivery_webhook_events')
    op.drop_index('ix_delivery_webhook_events_integration_id', table_name='delivery_webhook_events')
    op.drop_table('delivery_webhook_events')
