"""Persist durable versus legacy dispatch mode.

Revision ID: c3187ad460e2
Revises: f21b84de906c
"""

from alembic import op
import sqlalchemy as sa

revision = "c3187ad460e2"
down_revision = "f21b84de906c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("execution_mode", sa.String(20), nullable=False, server_default="legacy"))
    op.execute("UPDATE agent_runs SET execution_mode = 'durable' WHERE EXISTS (SELECT 1 FROM execution_jobs WHERE execution_jobs.agent_run_id = agent_runs.id AND execution_jobs.lineage_status = 'bound')")


def downgrade() -> None:
    durable = op.get_bind().execute(sa.text("SELECT count(*) FROM agent_runs WHERE execution_mode = 'durable'")).scalar()
    if durable:
        raise RuntimeError("cannot discard persisted execution lineage; use a forward migration")
    with op.batch_alter_table("agent_runs") as batch:
        batch.drop_column("execution_mode")
