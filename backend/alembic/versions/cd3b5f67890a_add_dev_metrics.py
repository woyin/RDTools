"""add_dev_metrics_tables

Revision ID: cd3b5f67890a
Revises: bc1a2e4f5678
Create Date: 2026-06-19 10:00:00

Adds work_item_metrics, metrics_daily, dev_events tables for the
development observability subsystem.
"""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID

revision = "cd3b5f67890a"
down_revision = "bc1a2e4f5678"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "work_item_metrics",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("work_item_id", GUID(), nullable=False),
        sa.Column("project_id", GUID(), nullable=True),
        sa.Column("metric_type", sa.String(length=50), nullable=False),
        sa.Column("value_seconds", sa.Float(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("phase_breakdown", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["work_item_id"], ["work_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_work_item_metrics_work_item_id", "work_item_metrics", ["work_item_id"])
    op.create_index("ix_work_item_metrics_project_id", "work_item_metrics", ["project_id"])
    op.create_index("ix_work_item_metrics_metric_type", "work_item_metrics", ["metric_type"])

    op.create_table(
        "metrics_daily",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("date", sa.DateTime(), nullable=False),
        sa.Column("project_id", GUID(), nullable=True),
        sa.Column("team_id", GUID(), nullable=True),
        sa.Column("metric_name", sa.String(length=80), nullable=False),
        sa.Column("p50", sa.Float(), nullable=True),
        sa.Column("p75", sa.Float(), nullable=True),
        sa.Column("p90", sa.Float(), nullable=True),
        sa.Column("p95", sa.Float(), nullable=True),
        sa.Column("avg", sa.Float(), nullable=True),
        sa.Column("count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("extra", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_metrics_daily_date", "metrics_daily", ["date"])
    op.create_index("ix_metrics_daily_project_id", "metrics_daily", ["project_id"])
    op.create_index("ix_metrics_daily_metric_name", "metrics_daily", ["metric_name"])

    op.create_table(
        "dev_events",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("project_id", GUID(), nullable=True),
        sa.Column("user_id", GUID(), nullable=True),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column("entity_type", sa.String(length=50), nullable=True),
        sa.Column("entity_id", sa.String(length=36), nullable=True),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dev_events_project_id", "dev_events", ["project_id"])
    op.create_index("ix_dev_events_event_type", "dev_events", ["event_type"])
    op.create_index("ix_dev_events_created_at", "dev_events", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_dev_events_created_at", table_name="dev_events")
    op.drop_index("ix_dev_events_event_type", table_name="dev_events")
    op.drop_index("ix_dev_events_project_id", table_name="dev_events")
    op.drop_table("dev_events")
    op.drop_index("ix_metrics_daily_metric_name", table_name="metrics_daily")
    op.drop_index("ix_metrics_daily_project_id", table_name="metrics_daily")
    op.drop_index("ix_metrics_daily_date", table_name="metrics_daily")
    op.drop_table("metrics_daily")
    op.drop_index("ix_work_item_metrics_metric_type", table_name="work_item_metrics")
    op.drop_index("ix_work_item_metrics_project_id", table_name="work_item_metrics")
    op.drop_index("ix_work_item_metrics_work_item_id", table_name="work_item_metrics")
    op.drop_table("work_item_metrics")
