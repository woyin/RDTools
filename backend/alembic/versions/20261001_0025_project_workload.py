"""Store project work weeks and member capacity coverage.

Revision ID: 20261001_0025
Revises: 20261001_0024
Create Date: 2026-10-01
"""

from alembic import op
import sqlalchemy as sa

revision = "20261001_0025"
down_revision = "20261001_0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "working_days",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[0,1,2,3,4]'"),
        ),
    )
    op.add_column(
        "executor_capacities",
        sa.Column("capacity_share", sa.Float(), nullable=True),
    )
    op.add_column(
        "executor_capacities",
        sa.Column(
            "unavailable_dates",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("executor_capacities", "unavailable_dates")
    op.drop_column("executor_capacities", "capacity_share")
    op.drop_column("projects", "working_days")
