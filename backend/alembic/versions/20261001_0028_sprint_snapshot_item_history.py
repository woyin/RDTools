"""Preserve per-item sprint history for report scope and status charts.

Revision ID: 20261001_0028
Revises: 20261001_0027
Create Date: 2026-10-01
"""

from alembic import op
import sqlalchemy as sa

revision = "20261001_0028"
down_revision = "20261001_0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sprint_snapshots") as batch:
        batch.alter_column(
            "total_points",
            existing_type=sa.Integer(),
            type_=sa.Float(),
            existing_nullable=False,
        )
        batch.alter_column(
            "completed_points",
            existing_type=sa.Integer(),
            type_=sa.Float(),
            existing_nullable=False,
        )
        batch.alter_column(
            "remaining_hours",
            existing_type=sa.Integer(),
            type_=sa.Float(),
            existing_nullable=False,
        )
        batch.add_column(sa.Column("snapshot_items", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("sprint_snapshots") as batch:
        batch.drop_column("snapshot_items")
        batch.alter_column(
            "remaining_hours",
            existing_type=sa.Float(),
            type_=sa.Integer(),
            existing_nullable=False,
        )
        batch.alter_column(
            "completed_points",
            existing_type=sa.Float(),
            type_=sa.Integer(),
            existing_nullable=False,
        )
        batch.alter_column(
            "total_points",
            existing_type=sa.Float(),
            type_=sa.Integer(),
            existing_nullable=False,
        )
