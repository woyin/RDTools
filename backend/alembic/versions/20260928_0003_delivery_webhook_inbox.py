"""Persist verified webhook receipts for asynchronous processing.

Revision ID: 20260928_0003
Revises: 20260928_0002
Create Date: 2026-09-28
"""

from alembic import op
import sqlalchemy as sa
import app.core.types


revision = "20260928_0003"
down_revision = "20260928_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("delivery_webhook_events") as batch_op:
        batch_op.add_column(sa.Column("payload", sa.Text(), nullable=True))
        batch_op.add_column(
            sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        )
        batch_op.add_column(
            sa.Column(
                "available_at", sa.DateTime(timezone=True),
                server_default=sa.func.now(), nullable=False,
            ),
        )
        batch_op.add_column(sa.Column("lease_owner", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("lease_token", app.core.types.GUID(), nullable=True))
        batch_op.add_column(
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        )
        batch_op.add_column(
            sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        )
        batch_op.add_column(
            sa.Column("payload_expires_at", sa.DateTime(timezone=True), nullable=True),
        )
        batch_op.alter_column(
            "status", existing_type=sa.String(length=50), server_default="received",
        )
        batch_op.create_check_constraint(
            "ck_delivery_webhook_events_status",
            "status in ('received', 'processing', 'processed', 'retryable', 'dead_letter')",
        )
    op.create_index(
        "ix_delivery_webhook_events_status_available",
        "delivery_webhook_events", ["status", "available_at"],
    )
    op.create_index(
        "ix_delivery_webhook_events_status_lease",
        "delivery_webhook_events", ["status", "lease_expires_at"],
    )
    op.create_index(
        "ix_delivery_webhook_events_payload_expires",
        "delivery_webhook_events", ["payload_expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_delivery_webhook_events_payload_expires", table_name="delivery_webhook_events")
    op.drop_index("ix_delivery_webhook_events_status_lease", table_name="delivery_webhook_events")
    op.drop_index("ix_delivery_webhook_events_status_available", table_name="delivery_webhook_events")
    with op.batch_alter_table("delivery_webhook_events") as batch_op:
        batch_op.drop_constraint("ck_delivery_webhook_events_status", type_="check")
        batch_op.alter_column(
            "status", existing_type=sa.String(length=50), server_default="processed",
        )
        batch_op.drop_column("payload_expires_at")
        batch_op.drop_column("processed_at")
        batch_op.drop_column("lease_expires_at")
        batch_op.drop_column("lease_token")
        batch_op.drop_column("lease_owner")
        batch_op.drop_column("available_at")
        batch_op.drop_column("attempt_count")
        batch_op.drop_column("payload")
