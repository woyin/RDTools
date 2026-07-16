"""add composite indexes for high-growth feeds

Revision ID: 20260713_0014
Revises: 20260707_0013
Create Date: 2026-07-13 00:14:00.000000
"""

from alembic import op

revision = "20260713_0014"
down_revision = "20260707_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_activity_logs_project_created",
        "activity_logs",
        ["project_id", "created_at"],
    )
    op.create_index(
        "ix_coding_agent_runs_project_created",
        "coding_agent_runs",
        ["project_id", "created_at"],
    )
    op.create_index(
        "ix_coding_agent_runs_user_created",
        "coding_agent_runs",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_integration_events_integration_created",
        "integration_events",
        ["integration_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_integration_events_integration_created",
        table_name="integration_events",
    )
    op.drop_index(
        "ix_coding_agent_runs_user_created",
        table_name="coding_agent_runs",
    )
    op.drop_index(
        "ix_coding_agent_runs_project_created",
        table_name="coding_agent_runs",
    )
    op.drop_index(
        "ix_activity_logs_project_created",
        table_name="activity_logs",
    )
