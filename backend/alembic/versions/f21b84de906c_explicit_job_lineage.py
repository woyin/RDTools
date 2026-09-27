"""Constrain job/run ownership and usage/attempt attribution.

Revision ID: f21b84de906c
Revises: e19a42cf730b
"""

import uuid

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID

revision = "f21b84de906c"
down_revision = "e19a42cf730b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("agent_runs") as batch:
        batch.create_unique_constraint("uq_agent_run_id_project", ["id", "project_id"])
    with op.batch_alter_table("coding_agent_runs") as batch:
        batch.create_unique_constraint("uq_coding_run_id_project", ["id", "project_id"])
    with op.batch_alter_table("execution_jobs") as batch:
        batch.add_column(sa.Column("agent_run_id", GUID(), nullable=True))
        batch.add_column(sa.Column("coding_run_id", GUID(), nullable=True))
        batch.add_column(sa.Column("lineage_status", sa.String(30), nullable=False, server_default="legacy_unresolved"))
        batch.create_index("ix_execution_jobs_agent_run_id", ["agent_run_id"])
        batch.create_index("ix_execution_jobs_coding_run_id", ["coding_run_id"])
        batch.create_unique_constraint("uq_execution_job_id_project", ["id", "project_id"])
        batch.create_check_constraint("ck_job_one_run_type", "agent_run_id IS NULL OR coding_run_id IS NULL")
        batch.create_check_constraint("ck_job_lineage_status",
            "(lineage_status = 'bound' AND (agent_run_id IS NOT NULL OR coding_run_id IS NOT NULL)) "
            "OR (lineage_status = 'legacy_unresolved' AND agent_run_id IS NULL AND coding_run_id IS NULL)")
        batch.create_check_constraint("ck_job_run_action",
            "(agent_run_id IS NULL OR action = 'agent_run') AND (coding_run_id IS NULL OR action = 'coding_run')")
        batch.create_foreign_key("fk_job_agent_run_project", "agent_runs", ["agent_run_id", "project_id"], ["id", "project_id"])
        batch.create_foreign_key("fk_job_coding_run_project", "coding_agent_runs", ["coding_run_id", "project_id"], ["id", "project_id"])
    with op.batch_alter_table("execution_attempts") as batch:
        batch.create_unique_constraint("uq_execution_attempt_id_job", ["id", "job_id"])
    with op.batch_alter_table("ai_usage_records") as batch:
        batch.add_column(sa.Column("job_id", GUID(), nullable=True))
        batch.add_column(sa.Column("attempt_id", GUID(), nullable=True))
        batch.add_column(sa.Column("work_item_id", GUID(), nullable=True))
        for column in ("job_id", "attempt_id", "work_item_id"):
            batch.create_index(f"ix_ai_usage_records_{column}", [column])
        batch.create_foreign_key("fk_usage_job_project", "execution_jobs", ["job_id", "project_id"], ["id", "project_id"])
        batch.create_foreign_key("fk_usage_attempt_job", "execution_attempts", ["attempt_id", "job_id"], ["id", "job_id"])
        batch.create_foreign_key("fk_usage_work_item", "work_items", ["work_item_id"], ["id"], ondelete="SET NULL")
        batch.create_check_constraint("ck_usage_attempt_requires_job", "attempt_id IS NULL OR job_id IS NOT NULL")
    _backfill_verified_payloads()


def _backfill_verified_payloads() -> None:
    # Never infer run_id == job_id, infer from an idempotency key, or choose
    # between contradictory references. Preserve every unresolved payload.
    bind = op.get_bind()
    jobs = sa.table("execution_jobs", sa.column("id", GUID()), sa.column("project_id", GUID()),
        sa.column("action", sa.String()), sa.column("payload", sa.JSON()),
        sa.column("agent_run_id", GUID()), sa.column("coding_run_id", GUID()),
        sa.column("lineage_status", sa.String()))
    for row in bind.execute(sa.select(jobs.c.id, jobs.c.project_id, jobs.c.action, jobs.c.payload)).mappings():
        if row["action"] not in ("agent_run", "coding_run") or not isinstance(row["payload"], dict):
            continue
        payload = row["payload"]
        column = "agent_run_id" if row["action"] == "agent_run" else "coding_run_id"
        opposite = "coding_run_id" if column == "agent_run_id" else "agent_run_id"
        if payload.get(opposite) is not None:
            continue
        references = [payload[key] for key in ("run_id", column) if payload.get(key) is not None]
        try:
            ids = {uuid.UUID(str(value)) for value in references}
            if len(ids) != 1:
                continue
            run_id = ids.pop()
            if payload.get("project_id") is not None and uuid.UUID(str(payload["project_id"])) != row["project_id"]:
                continue
        except (ValueError, TypeError, AttributeError):
            continue
        table_name = "agent_runs" if column == "agent_run_id" else "coding_agent_runs"
        runs = sa.table(table_name, sa.column("id", GUID()), sa.column("project_id", GUID()))
        match = bind.execute(sa.select(runs.c.id).where(runs.c.id == run_id, runs.c.project_id == row["project_id"])).first()
        if match is not None:
            bind.execute(jobs.update().where(jobs.c.id == row["id"]).values({column: run_id, "lineage_status": "bound"}))


def downgrade() -> None:
    bind = op.get_bind()
    bound = bind.execute(sa.text("SELECT count(*) FROM execution_jobs WHERE lineage_status = 'bound'")).scalar()
    attributed = bind.execute(sa.text("SELECT count(*) FROM ai_usage_records WHERE job_id IS NOT NULL OR attempt_id IS NOT NULL OR work_item_id IS NOT NULL")).scalar()
    if bound or attributed:
        raise RuntimeError("cannot discard persisted execution lineage; use a forward migration")
    with op.batch_alter_table("ai_usage_records") as batch:
        batch.drop_constraint("ck_usage_attempt_requires_job", type_="check")
        for name in ("fk_usage_job_project", "fk_usage_attempt_job", "fk_usage_work_item"):
            batch.drop_constraint(name, type_="foreignkey")
        for column in ("job_id", "attempt_id", "work_item_id"):
            batch.drop_index(f"ix_ai_usage_records_{column}")
            batch.drop_column(column)
    with op.batch_alter_table("execution_attempts") as batch:
        batch.drop_constraint("uq_execution_attempt_id_job", type_="unique")
    with op.batch_alter_table("execution_jobs") as batch:
        for name in ("fk_job_agent_run_project", "fk_job_coding_run_project"):
            batch.drop_constraint(name, type_="foreignkey")
        for name in ("ck_job_lineage_status", "ck_job_one_run_type", "ck_job_run_action"):
            batch.drop_constraint(name, type_="check")
        batch.drop_constraint("uq_execution_job_id_project", type_="unique")
        for column in ("agent_run_id", "coding_run_id"):
            batch.drop_index(f"ix_execution_jobs_{column}")
            batch.drop_column(column)
        batch.drop_column("lineage_status")
    with op.batch_alter_table("coding_agent_runs") as batch:
        batch.drop_constraint("uq_coding_run_id_project", type_="unique")
    with op.batch_alter_table("agent_runs") as batch:
        batch.drop_constraint("uq_agent_run_id_project", type_="unique")
