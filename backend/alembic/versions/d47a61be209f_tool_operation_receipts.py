"""Stable tool operation identities and atomic DB effect receipts.

Revision ID: d47a61be209f
Revises: c3187ad460e2
"""

from alembic import op
import sqlalchemy as sa
from app.core.types import GUID

revision = "d47a61be209f"
down_revision = "c3187ad460e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Legacy rows keep NULL identities: an old observation is not a receipt.
    with op.batch_alter_table("agent_run_steps") as batch:
        batch.add_column(sa.Column("operation_id", GUID(), nullable=True))
        batch.add_column(sa.Column("input_hash", sa.String(64), nullable=True))
        batch.add_column(sa.Column("job_id", GUID(), nullable=True))
        batch.add_column(sa.Column("attempt_id", GUID(), nullable=True))
        batch.add_column(sa.Column("effect_receipt", sa.JSON(), nullable=True))
        batch.create_unique_constraint("uq_agent_step_operation", ["run_id", "operation_id"])
        batch.create_foreign_key("fk_agent_step_job", "execution_jobs", ["job_id"], ["id"])
        batch.create_foreign_key("fk_agent_step_attempt_job", "execution_attempts",
                                 ["attempt_id", "job_id"], ["id", "job_id"])


def downgrade() -> None:
    recorded = op.get_bind().scalar(sa.text(
        "SELECT count(*) FROM agent_run_steps WHERE operation_id IS NOT NULL"
    ))
    if recorded:
        raise RuntimeError("cannot discard durable operation receipts; use a forward migration")
    with op.batch_alter_table("agent_run_steps") as batch:
        batch.drop_constraint("fk_agent_step_attempt_job", type_="foreignkey")
        batch.drop_constraint("fk_agent_step_job", type_="foreignkey")
        batch.drop_constraint("uq_agent_step_operation", type_="unique")
        for name in ("effect_receipt", "attempt_id", "job_id", "input_hash", "operation_id"):
            batch.drop_column(name)
