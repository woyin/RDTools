"""Backlog rank (fractional index) for work items (JR-M04).

- ``work_items.rank``: nullable base62 ASCII string, ``COLLATE "C"`` on
  PostgreSQL so index order matches bytewise order (SQLite BINARY already
  compares bytewise — the two databases sort identically).
- Backfill: per project, items are ranked by (created_at, id) using the
  fixed-width sequence scheme from ``app.work_items.ranking`` so backfilled
  ranks are short, ordered, and leave room for tail inserts.
- Index: ``ix_work_items_project_rank`` on (project_id, rank).

Downgrade drops the index and the column; no other dependency (task card
rollback).
"""

from alembic import op
import sqlalchemy as sa

from app.work_items.ranking import backfill_rank_at

revision = "20260928_0012"
down_revision = "20260928_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "work_items",
        sa.Column(
            "rank",
            sa.String(64).with_variant(sa.String(64, collation="C"), "postgresql"),
            nullable=True,
        ),
    )
    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            "SELECT id, project_id FROM work_items "
            "WHERE project_id IS NOT NULL "
            "ORDER BY project_id, created_at, id"
        )
    ).fetchall()
    counters: dict[object, int] = {}
    for work_item_id, project_id in rows:
        index = counters.get(project_id, 0)
        counters[project_id] = index + 1
        connection.execute(
            sa.text("UPDATE work_items SET rank = :rank WHERE id = :id"),
            {"rank": backfill_rank_at(index), "id": work_item_id},
        )
    op.create_index(
        "ix_work_items_project_rank", "work_items", ["project_id", "rank"]
    )
    with op.batch_alter_table("work_items") as batch_op:
        batch_op.create_unique_constraint(
            "uq_work_item_project_rank", ["project_id", "rank"]
        )


def downgrade() -> None:
    with op.batch_alter_table("work_items") as batch_op:
        batch_op.drop_constraint("uq_work_item_project_rank", type_="unique")
    op.drop_index("ix_work_items_project_rank", table_name="work_items")
    op.drop_column("work_items", "rank")
