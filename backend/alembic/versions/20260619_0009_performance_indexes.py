"""Add performance indexes for frequently queried columns.

Revision ID: 20260619_0009
Revises: 20260619_0008
Create Date: 2026-06-19
"""

from alembic import op
import sqlalchemy as sa

revision = "20260619_0009"
down_revision = "20260619_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # work_items: frequently filtered by status, type, project
    op.create_index("ix_work_items_project_status", "work_items", ["project_id", "status"])
    op.create_index("ix_work_items_project_type", "work_items", ["project_id", "type"])
    op.create_index("ix_work_items_owner", "work_items", ["owner_id"])
    op.create_index("ix_work_items_reporter", "work_items", ["reporter_id"])
    op.create_index("ix_work_items_due_date", "work_items", ["due_date"])
    op.create_index("ix_work_items_updated_at", "work_items", ["updated_at"])

    # requirements: frequently queried by project and status
    op.create_index("ix_requirements_project_status", "requirements", ["project_id", "status"])

    # sprints: frequently queried by project and status
    op.create_index("ix_sprints_project_status", "sprints", ["project_id", "status"])

    # test_cases: queried by requirement and project
    op.create_index("ix_test_cases_requirement", "test_cases", ["requirement_id"])

    # time_logs: aggregated by work_item and user
    op.create_index("ix_time_logs_work_item_date", "time_logs", ["work_item_id", "logged_date"])
    op.create_index("ix_time_logs_user_date", "time_logs", ["user_id", "logged_date"])

    # notifications: queried by recipient and status
    op.create_index("ix_notifications_recipient_status", "notifications", ["recipient_id", "status"])

    # comments: queried by entity
    op.create_index("ix_comments_entity_created", "comments", ["entity_type", "entity_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_comments_entity_created", table_name="comments")
    op.drop_index("ix_notifications_recipient_status", table_name="notifications")
    op.drop_index("ix_time_logs_user_date", table_name="time_logs")
    op.drop_index("ix_time_logs_work_item_date", table_name="time_logs")
    op.drop_index("ix_test_cases_requirement", table_name="test_cases")
    op.drop_index("ix_sprints_project_status", table_name="sprints")
    op.drop_index("ix_requirements_project_status", table_name="requirements")
    op.drop_index("ix_work_items_updated_at", table_name="work_items")
    op.drop_index("ix_work_items_due_date", table_name="work_items")
    op.drop_index("ix_work_items_reporter", table_name="work_items")
    op.drop_index("ix_work_items_owner", table_name="work_items")
    op.drop_index("ix_work_items_project_type", table_name="work_items")
    op.drop_index("ix_work_items_project_status", table_name="work_items")
