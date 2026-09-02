"""actor foundation

Revision ID: 20260902_0023
Revises: 20260812_0022
Create Date: 2026-09-02 00:00:00.000000

Actor foundation for hybrid human-agent teams (spec 2026-09-02):
- users.user_kind / users.agent_name      agent identity on user rows
- coding_agent_runs.work_item_id          delivery evidence chain (FK, SET NULL)
- kanban_card_moves.actor_type            executor typing for flow metrics
- audit_logs.actor_type                   executor typing for governance audit
- ai_decision_events                      append-only AI adoption ledger
"""
from alembic import op
import sqlalchemy as sa

from app.core.types import GUID

revision = "20260902_0023"
down_revision = "20260812_0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("user_kind", sa.String(length=20), server_default="human", nullable=False)
        )
        batch.add_column(sa.Column("agent_name", sa.String(length=100), nullable=True))
        batch.create_index("ix_users_user_kind", ["user_kind"])
        batch.create_unique_constraint("uq_users_agent_name", ["agent_name"])

    with op.batch_alter_table("coding_agent_runs") as batch:
        batch.add_column(sa.Column("work_item_id", GUID(), nullable=True))
        batch.create_index("ix_coding_agent_runs_work_item_id", ["work_item_id"])
        batch.create_foreign_key(
            "fk_coding_agent_runs_work_item_id",
            "work_items",
            ["work_item_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("kanban_card_moves") as batch:
        batch.add_column(
            sa.Column("actor_type", sa.String(length=20), server_default="human", nullable=False)
        )

    with op.batch_alter_table("audit_logs") as batch:
        batch.add_column(
            sa.Column("actor_type", sa.String(length=20), server_default="human", nullable=False)
        )

    op.create_table(
        "ai_decision_events",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("subject_type", sa.String(length=50), nullable=False),
        sa.Column("subject_id", GUID(), nullable=False),
        sa.Column("decision", sa.String(length=20), nullable=False),
        sa.Column("user_id", GUID(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_decision_events_subject_type", "ai_decision_events", ["subject_type"])
    op.create_index("ix_ai_decision_events_subject_id", "ai_decision_events", ["subject_id"])
    op.create_index("ix_ai_decision_events_user_id", "ai_decision_events", ["user_id"])
    op.create_index("ix_ai_decision_events_decided_at", "ai_decision_events", ["decided_at"])


def downgrade() -> None:
    op.drop_index("ix_ai_decision_events_decided_at", table_name="ai_decision_events")
    op.drop_index("ix_ai_decision_events_user_id", table_name="ai_decision_events")
    op.drop_index("ix_ai_decision_events_subject_id", table_name="ai_decision_events")
    op.drop_index("ix_ai_decision_events_subject_type", table_name="ai_decision_events")
    op.drop_table("ai_decision_events")

    with op.batch_alter_table("audit_logs") as batch:
        batch.drop_column("actor_type")
    with op.batch_alter_table("kanban_card_moves") as batch:
        batch.drop_column("actor_type")
    with op.batch_alter_table("coding_agent_runs") as batch:
        batch.drop_constraint("fk_coding_agent_runs_work_item_id", type_="foreignkey")
        batch.drop_index("ix_coding_agent_runs_work_item_id")
        batch.drop_column("work_item_id")
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("uq_users_agent_name", type_="unique")
        batch.drop_index("ix_users_user_kind")
        batch.drop_column("agent_name")
        batch.drop_column("user_kind")
