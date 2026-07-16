"""code agent: repository local_path + coding_agent_runs

Revision ID: 20260704_0011
Revises: 20260628_0010, ef4a7b890123
Create Date: 2026-07-04 00:11:00.000000

Adds:
  * repositories.local_path            (local working-copy for the agent)
  * coding_agent_runs table            (long-running ACP coding sessions)
  * coding_agent_run_events table      (streamed agent events, auditable)

Merges the two existing heads (20260628_0010, ef4a7b890123).
"""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID

revision = "20260704_0011"
down_revision = ("20260628_0010", "ef4a7b890123")
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "repositories",
        sa.Column("local_path", sa.String(length=1000), nullable=True),
    )

    op.create_table(
        "coding_agent_runs",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("repository_id", GUID(), nullable=True),
        sa.Column("project_id", GUID(), nullable=True),
        sa.Column("user_id", GUID(), nullable=False),
        sa.Column("agent_name", sa.String(length=100), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("workspace_path", sa.String(length=1000), nullable=False),
        sa.Column("base_revision", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="pending"),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("diff", sa.Text(), nullable=True),
        sa.Column("changed_files", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("timeout_seconds", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_coding_agent_runs_status", "coding_agent_runs", ["status"])
    op.create_index("ix_coding_agent_runs_user_id", "coding_agent_runs", ["user_id"])
    op.create_index("ix_coding_agent_runs_repository_id", "coding_agent_runs", ["repository_id"])

    op.create_table(
        "coding_agent_run_events",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("run_id", GUID(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=50), nullable=False),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["run_id"], ["coding_agent_runs.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_coding_agent_run_events_run_id", "coding_agent_run_events", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_coding_agent_run_events_run_id", table_name="coding_agent_run_events")
    op.drop_table("coding_agent_run_events")
    op.drop_index("ix_coding_agent_runs_repository_id", table_name="coding_agent_runs")
    op.drop_index("ix_coding_agent_runs_user_id", table_name="coding_agent_runs")
    op.drop_index("ix_coding_agent_runs_status", table_name="coding_agent_runs")
    op.drop_table("coding_agent_runs")
    op.drop_column("repositories", "local_path")
