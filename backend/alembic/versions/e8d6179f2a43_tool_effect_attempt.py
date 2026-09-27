"""Keep the completing attempt when a saved operation resumes on another lease.

Revision ID: e8d6179f2a43
Revises: d47a61be209f
"""

from alembic import op
import sqlalchemy as sa
from app.core.types import GUID

revision = "e8d6179f2a43"
down_revision = "d47a61be209f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing completions remain NULL; the original attempt alone cannot
    # prove which later lease committed a legacy result.
    with op.batch_alter_table("agent_run_steps") as batch:
        batch.add_column(sa.Column("effect_attempt_id", GUID(), nullable=True))
        batch.create_foreign_key("fk_agent_step_effect_attempt_job", "execution_attempts",
                                 ["effect_attempt_id", "job_id"], ["id", "job_id"])


def downgrade() -> None:
    recorded = op.get_bind().scalar(sa.text(
        "SELECT count(*) FROM agent_run_steps WHERE effect_attempt_id IS NOT NULL"
    ))
    if recorded:
        raise RuntimeError("cannot discard completed tool attempt lineage; use a forward migration")
    with op.batch_alter_table("agent_run_steps") as batch:
        batch.drop_constraint("fk_agent_step_effect_attempt_job", type_="foreignkey")
        batch.drop_column("effect_attempt_id")
