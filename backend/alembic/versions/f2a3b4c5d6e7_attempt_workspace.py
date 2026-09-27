"""Persist the isolated workspace assigned to a coding execution attempt.

Revision ID: f2a3b4c5d6e7
Revises: e8d6179f2a43
"""

from alembic import op
import sqlalchemy as sa

revision = "f2a3b4c5d6e7"
down_revision = "e8d6179f2a43"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "execution_attempts",
        sa.Column("workspace_path", sa.String(length=1000), nullable=True),
    )


def downgrade() -> None:
    recorded = op.get_bind().scalar(sa.text(
        "SELECT count(*) FROM execution_attempts WHERE workspace_path IS NOT NULL"
    ))
    if recorded:
        raise RuntimeError(
            "cannot discard coding attempt workspace lineage; use a forward migration"
        )
    op.drop_column("execution_attempts", "workspace_path")
