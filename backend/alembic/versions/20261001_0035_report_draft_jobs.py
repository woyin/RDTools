"""Allow project report drafts as durable system jobs (JR-AI08).

Revision ID: 20261001_0035
Revises: 20261001_0034
Create Date: 2026-10-05
"""

from alembic import op
import sqlalchemy as sa


revision = "20261001_0035"
down_revision = "20261001_0034"
branch_labels = None
depends_on = None


_LINEAGE_CHECK = (
    "(lineage_status = 'bound' AND (agent_run_id IS NOT NULL OR coding_run_id IS NOT NULL)) "
    "OR (lineage_status = 'legacy_unresolved' AND agent_run_id IS NULL AND coding_run_id IS NULL) "
    "OR (lineage_status = 'system' AND action IN ('scheduled_task', 'project_report_draft') "
    "AND agent_run_id IS NULL AND coding_run_id IS NULL)"
)


def upgrade() -> None:
    with op.batch_alter_table("execution_jobs") as batch:
        batch.drop_constraint("ck_job_lineage_status", type_="check")
        batch.create_check_constraint("ck_job_lineage_status", _LINEAGE_CHECK)


def downgrade() -> None:
    bind = op.get_bind()
    drafts = bind.execute(
        sa.text(
            "SELECT count(*) FROM execution_jobs "
            "WHERE lineage_status = 'system' AND action = 'project_report_draft'"
        )
    ).scalar()
    if drafts:
        raise RuntimeError("cannot remove project_report_draft jobs while they exist")
    with op.batch_alter_table("execution_jobs") as batch:
        batch.drop_constraint("ck_job_lineage_status", type_="check")
        batch.create_check_constraint(
            "ck_job_lineage_status",
            "(lineage_status = 'bound' AND (agent_run_id IS NOT NULL OR coding_run_id IS NOT NULL)) "
            "OR (lineage_status = 'legacy_unresolved' AND agent_run_id IS NULL AND coding_run_id IS NULL) "
            "OR (lineage_status = 'system' AND action = 'scheduled_task' "
            "AND agent_run_id IS NULL AND coding_run_id IS NULL)",
        )
