"""Add project and generation context to AI decision events.

Revision ID: 20260928_0001
Revises: fa17b30182ce
Create Date: 2026-09-28
"""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID


revision = "20260928_0001"
down_revision = "fa17b30182ce"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("ai_decision_events") as batch:
        batch.add_column(sa.Column("project_id", GUID(), nullable=True))
        batch.add_column(sa.Column("generation_batch_id", GUID(), nullable=True))
        batch.add_column(sa.Column("task_type", sa.String(length=50), nullable=True))
        batch.add_column(sa.Column("prompt_version", sa.String(length=50), nullable=True))
        batch.add_column(sa.Column("generated_at", sa.DateTime(), nullable=True))
        batch.create_foreign_key(
            "fk_ai_decision_events_project_id_projects",
            "projects",
            ["project_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_ai_decision_events_project_id", ["project_id"])
        batch.create_index(
            "ix_ai_decision_events_generation_batch_id", ["generation_batch_id"]
        )
        batch.create_index("ix_ai_decision_events_task_type", ["task_type"])
        batch.create_index("ix_ai_decision_events_prompt_version", ["prompt_version"])


def downgrade() -> None:
    with op.batch_alter_table("ai_decision_events") as batch:
        batch.drop_index("ix_ai_decision_events_prompt_version")
        batch.drop_index("ix_ai_decision_events_task_type")
        batch.drop_index("ix_ai_decision_events_generation_batch_id")
        batch.drop_index("ix_ai_decision_events_project_id")
        batch.drop_constraint(
            "fk_ai_decision_events_project_id_projects", type_="foreignkey"
        )
        batch.drop_column("generated_at")
        batch.drop_column("prompt_version")
        batch.drop_column("task_type")
        batch.drop_column("generation_batch_id")
        batch.drop_column("project_id")
