"""Add transaction-serialized project sequences for durable event replay.

Revision ID: 20260930_0022
Revises: 20260928_0021
Create Date: 2026-09-30
"""

from alembic import op
import sqlalchemy as sa

revision = "20260930_0022"
down_revision = "20260928_0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    project_columns = {column["name"] for column in inspector.get_columns("projects")}
    if "event_sequence" not in project_columns:
        op.add_column(
            "projects",
            sa.Column("event_sequence", sa.BigInteger(), nullable=False, server_default="0"),
        )
    activity_columns = {column["name"] for column in inspector.get_columns("activity_logs")}
    if "project_sequence" not in activity_columns:
        op.add_column(
            "activity_logs",
            sa.Column("project_sequence", sa.BigInteger(), nullable=True),
        )


    rows = bind.execute(
        sa.text(
            "SELECT id, project_id FROM activity_logs "
            "WHERE project_id IS NOT NULL ORDER BY project_id, created_at, id"
        )
    ).mappings()
    next_sequence: dict[str, int] = {}
    for row in rows:
        project_id = str(row["project_id"])
        next_sequence[project_id] = next_sequence.get(project_id, 0) + 1
        bind.execute(
            sa.text("UPDATE activity_logs SET project_sequence = :seq WHERE id = :id"),
            {"seq": next_sequence[project_id], "id": row["id"]},
        )
    for project_id, sequence in next_sequence.items():
        bind.execute(
            sa.text("UPDATE projects SET event_sequence = :seq WHERE id = :id"),
            {"seq": sequence, "id": project_id},
        )

    with op.batch_alter_table("activity_logs") as batch:
        batch.create_unique_constraint(
            "uq_activity_logs_project_sequence", ["project_id", "project_sequence"]
        )
        batch.create_index(
            "ix_activity_logs_project_sequence", ["project_id", "project_sequence"]
        )


def downgrade() -> None:
    with op.batch_alter_table("activity_logs") as batch:
        batch.drop_index("ix_activity_logs_project_sequence")
        batch.drop_constraint("uq_activity_logs_project_sequence", type_="unique")
        batch.drop_column("project_sequence")
    op.drop_column("projects", "event_sequence")
