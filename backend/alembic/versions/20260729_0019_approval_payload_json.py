"""add approval_requests.payload_json for structured agent approval data

Revision ID: 20260729_0019
Revises: 20260728_0018
Create Date: 2026-07-29 10:00:00.000000

Stores structured payload (diff, changed_files, tool, arguments, summary)
on ApprovalRequest so the frontend can render a real diff view for
agent-originated approvals instead of flattened description text.
"""
from alembic import op
import sqlalchemy as sa

revision = "20260729_0019"
down_revision = "20260728_0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "approval_requests",
        sa.Column("payload_json", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("approval_requests", "payload_json")
