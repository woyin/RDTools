"""Add opt-in project policy for unresolved work item blockers.

Revision ID: 20261001_0026
Revises: 20261001_0025
Create Date: 2026-10-01
"""

from alembic import op
import sqlalchemy as sa

revision = "20261001_0026"
down_revision = "20261001_0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "block_on_dependencies",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("projects", "block_on_dependencies")
