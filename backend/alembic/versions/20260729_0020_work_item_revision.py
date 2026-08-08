"""add optimistic-concurrency revision to work items

Revision ID: 20260729_0020
Revises: 20260729_0019
Create Date: 2026-07-29 21:30:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "20260729_0020"
down_revision = "20260729_0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "work_items",
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
    )


def downgrade() -> None:
    op.drop_column("work_items", "revision")
