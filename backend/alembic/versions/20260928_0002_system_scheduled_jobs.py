"""Allow durable system jobs without a run row.

Revision ID: 20260928_0002
Revises: 20260928_0001
Create Date: 2026-09-28
"""

from alembic import op
import sqlalchemy as sa


revision = "20260928_0002"
down_revision = "20260928_0001"
branch_labels = None
depends_on = None


_LINEAGE_CHECK = (
    "(lineage_status = 'bound' AND (agent_run_id IS NOT NULL OR coding_run_id IS NOT NULL)) "
    "OR (lineage_status = 'legacy_unresolved' AND agent_run_id IS NULL AND coding_run_id IS NULL) "
    "OR (lineage_status = 'system' AND action = 'scheduled_task' "
    "AND agent_run_id IS NULL AND coding_run_id IS NULL)"
)


def upgrade() -> None:
    with op.batch_alter_table("execution_jobs") as batch:
        batch.drop_constraint("ck_job_lineage_status", type_="check")
        batch.create_check_constraint("ck_job_lineage_status", _LINEAGE_CHECK)


def downgrade() -> None:
    bind = op.get_bind()
    scheduled = bind.execute(
        sa.text("SELECT count(*) FROM execution_jobs WHERE lineage_status = 'system'")
    ).scalar()
    if scheduled:
        raise RuntimeError("cannot remove system job lineage while scheduled jobs exist")
    with op.batch_alter_table("execution_jobs") as batch:
        batch.drop_constraint("ck_job_lineage_status", type_="check")
        batch.create_check_constraint(
            "ck_job_lineage_status",
            "(lineage_status = 'bound' AND (agent_run_id IS NOT NULL OR coding_run_id IS NOT NULL)) "
            "OR (lineage_status = 'legacy_unresolved' AND agent_run_id IS NULL AND coding_run_id IS NULL)",
        )
