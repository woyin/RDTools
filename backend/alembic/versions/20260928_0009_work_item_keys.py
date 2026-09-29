"""Project-scoped work item numbers and keys (JR-M01).

- ``work_items.number``: sequential per project, allocated atomically from
  ``projects.next_work_item_number``.
- ``projects.next_work_item_number``: allocation counter starting at 1.
- ``work_item_key_aliases``: keys an item carried before a cross-project
  move, so old ``PROJ-N`` references keep resolving.
- Backfill: existing items get 1..n per project ordered by ``created_at, id``;
  the project counter is set past the highest allocated number.
"""

from alembic import op
import sqlalchemy as sa

import app.core.types


revision = "20260928_0009"
down_revision = "20260928_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "work_items", sa.Column("number", sa.Integer(), nullable=True)
    )
    op.add_column(
        "projects",
        sa.Column(
            "next_work_item_number",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
    )

    # Backfill: per project, oldest first (created_at, id) gets 1..n.
    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            "SELECT id, project_id FROM work_items "
            "WHERE project_id IS NOT NULL ORDER BY project_id, created_at, id"
        )
    ).fetchall()
    counters: dict = {}
    for row in rows:
        counters[row.project_id] = counters.get(row.project_id, 0) + 1
        connection.execute(
            sa.text("UPDATE work_items SET number = :n WHERE id = :id"),
            {"n": counters[row.project_id], "id": row.id},
        )
    for project_id, highest in counters.items():
        connection.execute(
            sa.text(
                "UPDATE projects SET next_work_item_number = :n WHERE id = :id"
            ),
            {"n": highest + 1, "id": project_id},
        )

    with op.batch_alter_table("work_items") as batch:
        batch.create_unique_constraint(
            "uq_work_item_project_number", ["project_id", "number"]
        )

    op.create_table(
        "work_item_key_aliases",
        sa.Column(
            "id",
            app.core.types.GUID(),
            primary_key=True,
        ),
        sa.Column("key", sa.String(length=100), nullable=False),
        sa.Column(
            "work_item_id",
            app.core.types.GUID(),
            sa.ForeignKey("work_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_work_item_key_aliases_key", "work_item_key_aliases", ["key"], unique=True
    )
    op.create_index(
        "ix_work_item_key_aliases_work_item_id",
        "work_item_key_aliases",
        ["work_item_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_work_item_key_aliases_work_item_id", table_name="work_item_key_aliases"
    )
    op.drop_index("ix_work_item_key_aliases_key", table_name="work_item_key_aliases")
    op.drop_table("work_item_key_aliases")
    with op.batch_alter_table("work_items") as batch:
        batch.drop_constraint("uq_work_item_project_number", type_="unique")
        batch.drop_column("number")
    op.drop_column("projects", "next_work_item_number")
