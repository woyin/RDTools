"""workflow: team-scoped + visualization fields

Revision ID: 20260707_0013
Revises: 20260707_0012
Create Date: 2026-07-07 00:13:00.000000

Extends ``workflow_transitions``:
  * team_id — optional team ownership so teams customize their own workflow
  * node_color / node_position_x / node_position_y — visualization hints
  * is_terminal — marks a target status as a final state
The unique constraint is widened to include team_id (project+team+entity+
from+to). Uses batch mode for SQLite compatibility.
"""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID

revision = "20260707_0013"
down_revision = "20260707_0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workflow_transitions") as batch:
        batch.drop_constraint("uq_workflow_transition", type_="unique")
        batch.add_column(sa.Column("team_id", GUID(), nullable=True))
        batch.add_column(sa.Column("node_color", sa.String(length=20), nullable=True))
        batch.add_column(sa.Column("node_position_x", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("node_position_y", sa.Integer(), nullable=True))
        batch.add_column(
            sa.Column("is_terminal", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.create_unique_constraint(
            "uq_workflow_transition",
            ["project_id", "team_id", "entity_type", "from_status", "to_status"],
        )
    op.create_index("ix_workflow_transitions_team_id", "workflow_transitions", ["team_id"])


def downgrade() -> None:
    op.drop_index("ix_workflow_transitions_team_id", table_name="workflow_transitions")
    with op.batch_alter_table("workflow_transitions") as batch:
        batch.drop_constraint("uq_workflow_transition", type_="unique")
        batch.create_unique_constraint(
            "uq_workflow_transition",
            ["project_id", "entity_type", "from_status", "to_status"],
        )
        batch.drop_column("is_terminal")
        batch.drop_column("node_position_y")
        batch.drop_column("node_position_x")
        batch.drop_column("node_color")
        batch.drop_column("team_id")
