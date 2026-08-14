"""SP1-SP5 combined migration: all new tables and column additions.

Revision ID: 20260520_0003
Revises: 20260502_0002
Create Date: 2026-05-20
"""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID

revision = "20260520_0003"
down_revision = "20260502_0002"
branch_labels = None
depends_on = None


def guid_column(nullable: bool = True, **kwargs):
    return sa.Column(GUID(), nullable=nullable, **kwargs)


def upgrade() -> None:
    # === SP1: WorkItem extensions ===
    op.add_column("work_items", sa.Column("start_date", sa.Date(), nullable=True))
    op.add_column("work_items", sa.Column("original_estimate", sa.Float(), nullable=True))
    op.add_column("work_items", sa.Column("remaining_estimate", sa.Float(), nullable=True))
    op.add_column("work_items", sa.Column("completion_percentage", sa.Float(), nullable=True, server_default="0.0"))

    # custom_fields
    op.create_table(
        "custom_fields",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="project_id"),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("field_key", sa.String(100), nullable=False),
        sa.Column("field_type", sa.String(50), nullable=False),
        sa.Column("options", sa.Text(), nullable=True),
        sa.Column("required", sa.Boolean(), default=False),
        sa.Column("default_value", sa.String(500), nullable=True),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("sort_order", sa.Integer(), default=0),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "field_key", name="uq_custom_field_project_key"),
    )
    op.create_index("ix_custom_fields_project_id", "custom_fields", ["project_id"])

    # custom_field_values
    op.create_table(
        "custom_field_values",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="work_item_id"),
        guid_column(False, name="field_id"),
        sa.Column("value_text", sa.String(2000), nullable=True),
        sa.Column("value_number", sa.Float(), nullable=True),
        sa.Column("value_date", sa.Date(), nullable=True),
        sa.Column("value_json", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["work_item_id"], ["work_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["field_id"], ["custom_fields.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("work_item_id", "field_id", name="uq_field_value_item_field"),
    )
    op.create_index("ix_custom_field_values_work_item_id", "custom_field_values", ["work_item_id"])
    op.create_index("ix_custom_field_values_field_id", "custom_field_values", ["field_id"])

    # saved_filters
    op.create_table(
        "saved_filters",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        guid_column(False, name="owner_id"),
        guid_column(True, name="project_id"),
        sa.Column("is_shared", sa.Boolean(), default=False),
        sa.Column("conditions", sa.Text(), nullable=False),
        sa.Column("sort", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_saved_filters_owner_id", "saved_filters", ["owner_id"])
    op.create_index("ix_saved_filters_project_id", "saved_filters", ["project_id"])

    # time_logs
    op.create_table(
        "time_logs",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="work_item_id"),
        guid_column(False, name="user_id"),
        sa.Column("hours", sa.Float(), nullable=False),
        sa.Column("logged_date", sa.Date(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("activity_type", sa.String(50), nullable=True),
        sa.ForeignKeyConstraint(["work_item_id"], ["work_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_time_logs_work_item_id", "time_logs", ["work_item_id"])
    op.create_index("ix_time_logs_user_id", "time_logs", ["user_id"])
    op.create_index("ix_time_logs_logged_date", "time_logs", ["logged_date"])

    # === SP2: AI Schedule + Risk Alerts ===
    op.create_table(
        "ai_schedule_suggestions",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(True, name="sprint_id"),
        guid_column(False, name="project_id"),
        guid_column(False, name="suggested_by"),
        sa.Column("suggestion", sa.Text(), nullable=False),
        sa.Column("accepted", sa.Boolean(), nullable=True),
        sa.Column("feedback", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["sprint_id"], ["sprints.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["suggested_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_schedule_suggestions_sprint_id", "ai_schedule_suggestions", ["sprint_id"])
    op.create_index("ix_ai_schedule_suggestions_project_id", "ai_schedule_suggestions", ["project_id"])

    op.create_table(
        "risk_alerts",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="project_id"),
        sa.Column("risk_type", sa.String(50), nullable=False),
        sa.Column("severity", sa.String(50), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column("suggested_action", sa.Text(), nullable=True),
        sa.Column("status", sa.String(50), nullable=False),
        guid_column(True, name="acknowledged_by"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["acknowledged_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_risk_alerts_project_id", "risk_alerts", ["project_id"])
    op.create_index("ix_risk_alerts_risk_type", "risk_alerts", ["risk_type"])
    op.create_index("ix_risk_alerts_status", "risk_alerts", ["status"])

    # === SP3: Sprint Snapshots + Dashboards ===
    op.create_table(
        "sprint_snapshots",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="sprint_id"),
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column("total_items", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completed_items", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_points", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completed_points", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("remaining_hours", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["sprint_id"], ["sprints.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("sprint_id", "snapshot_date", name="uq_sprint_snapshot_sprint_date"),
    )
    op.create_index("ix_sprint_snapshots_sprint_id", "sprint_snapshots", ["sprint_id"])

    op.create_table(
        "dashboards",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="owner_id"),
        guid_column(True, name="project_id"),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("is_shared", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("layout", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dashboards_owner_id", "dashboards", ["owner_id"])
    op.create_index("ix_dashboards_project_id", "dashboards", ["project_id"])

    op.create_table(
        "dashboard_widgets",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="dashboard_id"),
        sa.Column("widget_type", sa.String(50), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("config", sa.Text(), nullable=True),
        sa.Column("position_x", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("position_y", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("width", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("height", sa.Integer(), nullable=False, server_default="3"),
        sa.ForeignKeyConstraint(["dashboard_id"], ["dashboards.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dashboard_widgets_dashboard_id", "dashboard_widgets", ["dashboard_id"])

    # === SP4: Integrations ===
    op.create_table(
        "integrations",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="project_id"),
        sa.Column("integration_type", sa.String(50), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("config", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), default=True),
        sa.Column("webhook_token", sa.String(64), nullable=False, unique=True),
        sa.Column("last_sync_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "integration_type in ('github', 'gitlab', 'jenkins', 'github_actions', "
            "'feishu', 'dingtalk', 'slack', 'generic_webhook')",
            name="ck_integration_type",
        ),
    )
    op.create_index("ix_integrations_project_id", "integrations", ["project_id"])
    op.create_index("ix_integrations_project_type", "integrations", ["project_id", "integration_type"])
    op.create_index("ix_integrations_project_enabled", "integrations", ["project_id", "enabled"])

    op.create_table(
        "integration_events",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="integration_id"),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("external_id", sa.String(255), nullable=True),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column("processed", sa.Boolean(), default=False),
        sa.Column("result", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["integration_id"], ["integrations.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "event_type in ('push', 'pull_request', 'pull_request_merge', "
            "'build_started', 'build_completed', 'im_command', 'im_message', 'custom')",
            name="ck_integration_event_type",
        ),
    )
    op.create_index("ix_integration_events_integration_id", "integration_events", ["integration_id"])
    op.create_index("ix_integration_events_integration_processed", "integration_events", ["integration_id", "processed"])

    op.create_table(
        "outbound_webhooks",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="project_id"),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("url", sa.String(1000), nullable=False),
        sa.Column("secret", sa.String(255), nullable=True),
        sa.Column("events", sa.Text(), nullable=True),
        sa.Column("headers", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), default=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_outbound_webhooks_project_id", "outbound_webhooks", ["project_id"])
    op.create_index("ix_outbound_webhooks_project_enabled", "outbound_webhooks", ["project_id", "enabled"])

    op.create_table(
        "webhook_delivery_logs",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="webhook_id"),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("response_body", sa.Text(), nullable=True),
        sa.Column("success", sa.Boolean(), default=False),
        sa.Column("attempts", sa.Integer(), default=1),
        sa.Column("delivered_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["webhook_id"], ["outbound_webhooks.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_webhook_delivery_logs_webhook_id", "webhook_delivery_logs", ["webhook_id"])
    op.create_index("ix_webhook_delivery_logs_webhook_created", "webhook_delivery_logs", ["webhook_id", "created_at"])

    # === SP5: Attachments, NotificationPreferences, AuditLogs ===
    op.create_table(
        "attachments",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("entity_type", sa.String(50), nullable=False),
        guid_column(False, name="entity_id"),
        guid_column(False, name="uploaded_by"),
        sa.Column("filename", sa.String(500), nullable=False),
        sa.Column("content_type", sa.String(255), nullable=False),
        sa.Column("file_size", sa.BigInteger, nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_attachments_entity_type", "attachments", ["entity_type"])
    op.create_index("ix_attachments_entity_id", "attachments", ["entity_id"])
    op.create_index("ix_attachments_uploaded_by", "attachments", ["uploaded_by"])

    op.create_table(
        "notification_preferences",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="user_id"),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("channels", sa.Text(), nullable=True),
        guid_column(nullable=True, name="project_id"),
        sa.Column("enabled", sa.Boolean(), default=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_notification_preferences_user_id", "notification_preferences", ["user_id"])

    op.create_table(
        "audit_logs",
        guid_column(False, name="id"),
        guid_column(nullable=True, name="user_id"),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(50), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=True),
        sa.Column("changes", sa.Text(), nullable=True),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("user_agent", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_entity_type", "audit_logs", ["entity_type"])
    op.create_index("ix_audit_logs_entity_id", "audit_logs", ["entity_id"])

    # Notification extensions (SP5)
    op.add_column("notifications", sa.Column("mention_context", sa.String(200), nullable=True))
    op.add_column("notifications", sa.Column("related_entity_type", sa.String(50), nullable=True))
    op.add_column("notifications", sa.Column("related_entity_id", GUID(), nullable=True))


def downgrade() -> None:
    # SP5 extensions
    op.drop_column("notifications", "related_entity_id")
    op.drop_column("notifications", "related_entity_type")
    op.drop_column("notifications", "mention_context")

    # SP5 tables
    op.drop_table("audit_logs")
    op.drop_table("notification_preferences")
    op.drop_table("attachments")

    # SP4 tables
    op.drop_table("webhook_delivery_logs")
    op.drop_table("outbound_webhooks")
    op.drop_table("integration_events")
    op.drop_table("integrations")

    # SP3 tables
    op.drop_table("dashboard_widgets")
    op.drop_table("dashboards")
    op.drop_table("sprint_snapshots")

    # SP2 tables
    op.drop_table("risk_alerts")
    op.drop_table("ai_schedule_suggestions")

    # SP1 tables
    op.drop_table("time_logs")
    op.drop_table("saved_filters")
    op.drop_table("custom_field_values")
    op.drop_table("custom_fields")

    # SP1 WorkItem extensions
    op.drop_column("work_items", "completion_percentage")
    op.drop_column("work_items", "remaining_estimate")
    op.drop_column("work_items", "original_estimate")
    op.drop_column("work_items", "start_date")
