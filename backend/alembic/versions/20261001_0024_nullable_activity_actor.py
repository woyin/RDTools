"""Allow system events without a human user on the activity stream.

Revision ID: 20261001_0024
Revises: 20261001_0023
Create Date: 2026-10-01
"""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID

revision = "20261001_0024"
down_revision = "20261001_0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("activity_logs") as batch:
        batch.alter_column(
            "user_id",
            existing_type=GUID(),
            existing_nullable=False,
            nullable=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    has_unattributed_events = bind.scalar(
        sa.text("SELECT 1 FROM activity_logs WHERE user_id IS NULL LIMIT 1")
    )
    if has_unattributed_events:
        raise RuntimeError(
            "Cannot restore activity_logs.user_id NOT NULL while system events "
            "without a user exist; reconcile those events before downgrade."
        )
    with op.batch_alter_table("activity_logs") as batch:
        batch.alter_column(
            "user_id",
            existing_type=GUID(),
            existing_nullable=True,
            nullable=False,
        )
