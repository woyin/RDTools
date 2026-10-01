"""Add durable, idempotent project AI automation draft runs."""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID


revision = "20261001_0034"
down_revision = "20261001_0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("automation_rules") as batch:
        batch.drop_constraint("ck_automation_rule_trigger", type_="check")
        batch.drop_constraint("ck_automation_rule_action", type_="check")
        batch.create_check_constraint(
            "ck_automation_rule_trigger",
            "trigger in ('status_changed', 'test_failed', 'approval_decided', 'release_ready', 'manual', 'work_item_created', 'work_item_updated', 'weekly_schedule')",
        )
        batch.create_check_constraint(
            "ck_automation_rule_action",
            "action in ('create_issue', 'create_approval', 'notify_owner', 'generate_ai_summary', 'update_status', 'generate_ai_draft')",
        )
        batch.add_column(sa.Column("created_by_id", GUID(), nullable=True))
        batch.add_column(sa.Column("version", sa.Integer(), server_default="1", nullable=False))
        batch.create_foreign_key(
            "fk_automation_rules_created_by_id_users",
            "users",
            ["created_by_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("automation_runs") as batch:
        batch.drop_constraint("ck_automation_run_status", type_="check")
        batch.create_check_constraint(
            "ck_automation_run_status",
            "status in ('pending', 'running', 'success', 'failed', 'skipped', 'cancelled')",
        )
        batch.add_column(sa.Column("idempotency_key", sa.String(length=100), nullable=True))
        batch.add_column(sa.Column("job_id", GUID(), nullable=True))
        batch.add_column(sa.Column("draft_id", GUID(), nullable=True))
        batch.add_column(sa.Column("reviewer_id", GUID(), nullable=True))
        batch.add_column(sa.Column("source_ref", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("source_revision", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("rule_version", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("error_code", sa.String(length=50), nullable=True))
        batch.add_column(sa.Column("model_name", sa.String(length=100), nullable=True))
        batch.create_foreign_key(
            "fk_automation_runs_job_id_execution_jobs",
            "execution_jobs",
            ["job_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_foreign_key(
            "fk_automation_runs_draft_id_ai_drafts",
            "ai_drafts",
            ["draft_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_foreign_key(
            "fk_automation_runs_reviewer_id_users",
            "users",
            ["reviewer_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_unique_constraint("uq_automation_run_idempotency_key", ["idempotency_key"])


def downgrade() -> None:
    with op.batch_alter_table("automation_runs") as batch:
        batch.drop_constraint("uq_automation_run_idempotency_key", type_="unique")
        batch.drop_constraint("fk_automation_runs_reviewer_id_users", type_="foreignkey")
        batch.drop_constraint("fk_automation_runs_draft_id_ai_drafts", type_="foreignkey")
        batch.drop_constraint("fk_automation_runs_job_id_execution_jobs", type_="foreignkey")
        batch.drop_constraint("ck_automation_run_status", type_="check")
        batch.create_check_constraint(
            "ck_automation_run_status", "status in ('pending', 'success', 'failed', 'skipped')"
        )
        for column in (
            "model_name", "error_code", "rule_version", "source_revision", "source_ref",
            "reviewer_id", "draft_id", "job_id", "idempotency_key",
        ):
            batch.drop_column(column)

    with op.batch_alter_table("automation_rules") as batch:
        batch.drop_constraint("fk_automation_rules_created_by_id_users", type_="foreignkey")
        batch.drop_column("version")
        batch.drop_column("created_by_id")
        batch.drop_constraint("ck_automation_rule_action", type_="check")
        batch.drop_constraint("ck_automation_rule_trigger", type_="check")
        batch.create_check_constraint(
            "ck_automation_rule_trigger",
            "trigger in ('status_changed', 'test_failed', 'approval_decided', 'release_ready', 'manual')",
        )
        batch.create_check_constraint(
            "ck_automation_rule_action",
            "action in ('create_issue', 'create_approval', 'notify_owner', 'generate_ai_summary', 'update_status')",
        )
