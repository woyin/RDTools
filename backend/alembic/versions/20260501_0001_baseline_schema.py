"""Frozen initial schema.

Revision ID: 20260501_0001
Revises:
Create Date: 2026-05-01

This is deliberately a schema snapshot rather than ``Base.metadata.create_all``.
Migrations must not change their historical output when application models evolve.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID


revision: str = "20260501_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def guid(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, GUID(), nullable=nullable)


def audit_columns() -> list[sa.Column]:
    return [
        guid("id", nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("username", sa.String(100), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("hashed_password", sa.String(255)),
        sa.Column("full_name", sa.String(255)),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("role", sa.String(50), nullable=False),
        sa.Column("external_id", sa.String(255)),
        *audit_columns(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("external_id"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_username", "users", ["username"], unique=True)

    op.create_table(
        "projects",
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("key", sa.String(20), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("status", sa.String(50), nullable=False),
        guid("owner_id", nullable=False),
        *audit_columns(),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_projects_key", "projects", ["key"], unique=True)

    op.create_table(
        "comments",
        sa.Column("entity_type", sa.String(50), nullable=False),
        guid("entity_id", nullable=False),
        guid("author_id", nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        guid("parent_id"),
        *audit_columns(),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["parent_id"], ["comments.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_comments_entity_id", "comments", ["entity_id"])
    op.create_index("ix_comments_entity_type", "comments", ["entity_type"])

    op.create_table(
        "requirements",
        guid("project_id", nullable=False), guid("parent_id"),
        sa.Column("title", sa.String(500), nullable=False), sa.Column("description", sa.Text()),
        sa.Column("type", sa.String(50), nullable=False), sa.Column("priority", sa.String(50), nullable=False),
        sa.Column("status", sa.String(50), nullable=False), guid("assignee_id"),
        guid("reporter_id", nullable=False), sa.Column("acceptance_criteria", sa.Text()),
        sa.Column("notes", sa.Text()), sa.Column("sort_order", sa.Integer(), nullable=False),
        *audit_columns(),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["parent_id"], ["requirements.id"]),
        sa.ForeignKeyConstraint(["assignee_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["reporter_id"], ["users.id"]), sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "sprints", guid("project_id", nullable=False), sa.Column("name", sa.String(255), nullable=False),
        sa.Column("goal", sa.Text()), sa.Column("status", sa.String(50), nullable=False),
        sa.Column("start_date", sa.Date()), sa.Column("end_date", sa.Date()), *audit_columns(),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]), sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "wiki_spaces", guid("project_id", nullable=False), sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text()), sa.Column("icon", sa.String(50)), *audit_columns(),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]), sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "activity_logs", guid("project_id"), guid("user_id", nullable=False),
        sa.Column("action", sa.String(50), nullable=False), sa.Column("entity_type", sa.String(50), nullable=False),
        guid("entity_id", nullable=False), sa.Column("entity_title", sa.String(500), nullable=False),
        sa.Column("details", sa.Text()), *audit_columns(),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]), sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_activity_logs_project_id", "activity_logs", ["project_id"])

    op.create_table(
        "project_members", guid("project_id", nullable=False), guid("user_id", nullable=False),
        sa.Column("role", sa.String(50), nullable=False), *audit_columns(),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]), sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("project_id", "user_id", name="uq_project_member"),
    )
    op.create_index("ix_project_members_project_id", "project_members", ["project_id"])
    op.create_index("ix_project_members_user_id", "project_members", ["user_id"])
    op.create_table(
        "repositories", guid("project_id", nullable=False), sa.Column("name", sa.String(255), nullable=False),
        sa.Column("url", sa.String(500), nullable=False), sa.Column("description", sa.Text()),
        sa.Column("default_branch", sa.String(100), nullable=False), *audit_columns(),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]), sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_repositories_project_id", "repositories", ["project_id"])

    op.create_table(
        "sprint_items", guid("sprint_id", nullable=False), guid("requirement_id"),
        sa.Column("item_type", sa.String(50), nullable=False), sa.Column("title", sa.String(500), nullable=False),
        sa.Column("description", sa.Text()), sa.Column("status", sa.String(50), nullable=False),
        guid("assignee_id"), sa.Column("story_points", sa.Integer()), *audit_columns(),
        sa.ForeignKeyConstraint(["sprint_id"], ["sprints.id"]), sa.ForeignKeyConstraint(["requirement_id"], ["requirements.id"]),
        sa.ForeignKeyConstraint(["assignee_id"], ["users.id"]), sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "test_cases", guid("project_id", nullable=False), guid("requirement_id"),
        sa.Column("title", sa.String(500), nullable=False), sa.Column("description", sa.Text()),
        sa.Column("preconditions", sa.Text()), sa.Column("steps", sa.Text()), sa.Column("expected_result", sa.Text()),
        sa.Column("priority", sa.String(50), nullable=False), sa.Column("status", sa.String(50), nullable=False),
        sa.Column("type", sa.String(50), nullable=False), guid("assignee_id"),
        sa.Column("ai_generated", sa.Boolean(), nullable=False), *audit_columns(),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]), sa.ForeignKeyConstraint(["requirement_id"], ["requirements.id"]),
        sa.ForeignKeyConstraint(["assignee_id"], ["users.id"]), sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "wiki_pages", guid("space_id", nullable=False), guid("parent_id"),
        sa.Column("title", sa.String(500), nullable=False), sa.Column("content", sa.Text()), guid("author_id", nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False), sa.Column("is_archived", sa.Boolean(), nullable=False), *audit_columns(),
        sa.ForeignKeyConstraint(["space_id"], ["wiki_spaces.id"]), sa.ForeignKeyConstraint(["parent_id"], ["wiki_pages.id"]),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"]), sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "wiki_comments", guid("page_id", nullable=False), guid("author_id", nullable=False),
        sa.Column("content", sa.Text(), nullable=False), guid("parent_id"), *audit_columns(),
        sa.ForeignKeyConstraint(["page_id"], ["wiki_pages.id"]), sa.ForeignKeyConstraint(["author_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["parent_id"], ["wiki_comments.id"]), sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "wiki_page_versions", guid("page_id", nullable=False), sa.Column("content", sa.Text(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False), guid("edited_by", nullable=False),
        sa.Column("edit_summary", sa.String(500)), *audit_columns(),
        sa.ForeignKeyConstraint(["page_id"], ["wiki_pages.id"]), sa.ForeignKeyConstraint(["edited_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "notification_channels", guid("project_id", nullable=False), sa.Column("name", sa.String(255), nullable=False),
        sa.Column("channel_type", sa.String(50), nullable=False), sa.Column("target", sa.Text()),
        sa.Column("is_active", sa.Boolean(), nullable=False), *audit_columns(),
        sa.CheckConstraint("channel_type in ('in_app', 'webhook', 'email', 'slack')", name="ck_notification_channel_type"),
        sa.CheckConstraint("channel_type = 'in_app' or (target is not null and length(trim(target)) > 0)", name="ck_notification_channel_target_required"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]), sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "name", name="uq_notification_channel_project_name"),
    )
    op.create_index("ix_notification_channels_project_id", "notification_channels", ["project_id"])
    op.create_index("ix_notification_channels_project_active", "notification_channels", ["project_id", "is_active"])
    op.create_table(
        "workflow_transitions", guid("project_id"), sa.Column("entity_type", sa.String(50), nullable=False),
        sa.Column("name", sa.String(255), nullable=False), sa.Column("from_status", sa.String(80), nullable=False),
        sa.Column("to_status", sa.String(80), nullable=False), sa.Column("role_required", sa.String(50)),
        sa.Column("guard_description", sa.Text()), sa.Column("automation_hint", sa.Text()),
        sa.Column("sort_order", sa.Integer(), nullable=False), sa.Column("is_active", sa.Boolean(), nullable=False), *audit_columns(),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]), sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "entity_type", "from_status", "to_status", name="uq_workflow_transition"),
    )
    op.create_index("ix_workflow_transitions_project_id", "workflow_transitions", ["project_id"])
    op.create_table(
        "releases", guid("project_id", nullable=False),
        sa.Column("name", sa.String(255), nullable=False), sa.Column("version", sa.String(80), nullable=False),
        sa.Column("description", sa.Text()), sa.Column("status", sa.String(50), nullable=False),
        sa.Column("target_date", sa.Date()), sa.Column("released_at", sa.DateTime()),
        guid("owner_id"), sa.Column("release_notes", sa.Text()), sa.Column("risk_summary", sa.Text()),
        *audit_columns(), sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]), sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_releases_project_id", "releases", ["project_id"])
    op.create_table(
        "issues", guid("project_id", nullable=False), sa.Column("issue_key", sa.String(80), nullable=False),
        sa.Column("issue_type", sa.String(50), nullable=False), sa.Column("summary", sa.String(500), nullable=False),
        sa.Column("description", sa.Text()), sa.Column("status", sa.String(50), nullable=False),
        sa.Column("priority", sa.String(50), nullable=False), sa.Column("severity", sa.String(50)), sa.Column("labels", sa.Text()),
        sa.Column("environment", sa.Text()), sa.Column("reproduction_steps", sa.Text()), sa.Column("acceptance_criteria", sa.Text()),
        sa.Column("story_points", sa.Integer()), sa.Column("due_date", sa.Date()), sa.Column("ai_triage", sa.Text()),
        guid("requirement_id"), guid("sprint_id"), guid("test_case_id"), guid("release_id"), guid("assignee_id"), guid("reporter_id", nullable=False),
        *audit_columns(), sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["requirement_id"], ["requirements.id"]), sa.ForeignKeyConstraint(["sprint_id"], ["sprints.id"]),
        sa.ForeignKeyConstraint(["test_case_id"], ["test_cases.id"]), sa.ForeignKeyConstraint(["release_id"], ["releases.id"]),
        sa.ForeignKeyConstraint(["assignee_id"], ["users.id"]), sa.ForeignKeyConstraint(["reporter_id"], ["users.id"]), sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_issues_project_id", "issues", ["project_id"])
    op.create_index("ix_issues_issue_key", "issues", ["issue_key"], unique=True)
    op.create_index("ix_issues_status", "issues", ["status"])
    op.create_table(
        "approval_requests", guid("project_id", nullable=False), sa.Column("entity_type", sa.String(50), nullable=False),
        guid("entity_id"), sa.Column("title", sa.String(500), nullable=False), sa.Column("description", sa.Text()),
        sa.Column("status", sa.String(50), nullable=False), guid("requester_id", nullable=False), guid("approver_id"),
        sa.Column("decision_notes", sa.Text()), sa.Column("decided_at", sa.DateTime()), sa.Column("ai_review", sa.Text()),
        *audit_columns(), sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["requester_id"], ["users.id"]), sa.ForeignKeyConstraint(["approver_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_approval_requests_project_id", "approval_requests", ["project_id"])
    op.create_index("ix_approval_requests_requester_id", "approval_requests", ["requester_id"])
    op.create_index("ix_approval_requests_approver_id", "approval_requests", ["approver_id"])
    op.create_table(
        "notifications", guid("project_id", nullable=False), guid("channel_id"), guid("recipient_id"),
        sa.Column("title", sa.String(500), nullable=False), sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(50), nullable=False), sa.Column("provider_response", sa.Text()), sa.Column("sent_at", sa.DateTime()),
        *audit_columns(), sa.CheckConstraint("status in ('pending', 'sent', 'failed')", name="ck_notification_status"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]), sa.ForeignKeyConstraint(["channel_id"], ["notification_channels.id"]),
        sa.ForeignKeyConstraint(["recipient_id"], ["users.id"]), sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_notifications_project_id", "notifications", ["project_id"])


def downgrade() -> None:
    for table in (
        "wiki_page_versions", "wiki_comments", "wiki_pages", "test_cases", "sprint_items", "repositories",
        "notifications", "approval_requests", "issues", "releases", "workflow_transitions", "notification_channels", "project_members", "activity_logs", "wiki_spaces", "sprints",
        "requirements", "comments", "projects", "users",
    ):
        op.drop_table(table)
