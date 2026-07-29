"""add agent_run workspace_path and error_code for resume (ADR-0002)

Revision ID: 20260728_0018
Revises: 20260713_0017
Create Date: 2026-07-28 14:00:00.000000

Adds two nullable columns to agent_runs so the approval -> resume loop
(ADR-0002) can survive across requests:
- workspace_path: the per-run sandbox clone path, persisted when
  ApprovalRequired is caught so resume bypasses the in-memory cache.
- error_code: structured failure code from AgentError classification.
"""
from alembic import op
import sqlalchemy as sa

revision = "20260728_0018"
down_revision = "20260713_0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_runs",
        sa.Column("workspace_path", sa.Text(), nullable=True),
    )
    op.add_column(
        "agent_runs",
        sa.Column("error_code", sa.String(length=50), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("agent_runs", "error_code")
    op.drop_column("agent_runs", "workspace_path")
