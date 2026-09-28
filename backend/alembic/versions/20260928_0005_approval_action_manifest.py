"""Bind managed approvals to exact actions and delivery inputs."""

from alembic import op
import sqlalchemy as sa

revision = "20260928_0005"
down_revision = "20260928_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "approval_requests",
        sa.Column("approval_manifest_json", sa.Text(), nullable=True),
    )
    op.add_column(
        "approval_requests",
        sa.Column("approval_manifest_hash", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("approval_requests", "approval_manifest_hash")
    op.drop_column("approval_requests", "approval_manifest_json")
