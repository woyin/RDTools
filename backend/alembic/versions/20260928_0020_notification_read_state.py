"""notification read state (JR-U08)

Revision ID: 20260928_0020
Revises: 20260928_0019
Create Date: 2026-09-30
"""

from alembic import op
import sqlalchemy as sa

revision: str = "20260928_0020"
down_revision: str = "20260928_0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "notifications",
        sa.Column("read_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("notifications", "read_at")
