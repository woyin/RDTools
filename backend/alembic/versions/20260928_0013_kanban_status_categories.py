"""Kanban multi-status columns + default board per project (JR-W01).

- ``kanban_columns.statuses``: nullable JSON list of work-item statuses a
  column counts; ``NULL`` keeps the historical single ``status_key``
  behaviour.
- Backfill: every project without any board gets the default board
  (待处理/进行中/待验证/完成) whose columns cover all seven statuses via
  ``statuses``.

Downgrade only drops the ``statuses`` column. Boards created by the
backfill are intentionally kept (they hold user data once adopted) —
recorded as an autonomous decision in the execution log (JR-W01).
"""

from alembic import op
import sqlalchemy as sa

import json
import uuid

from app.work_items.categories import statuses_in_category

revision = "20260928_0013"
down_revision = "20260928_0012"
branch_labels = None
depends_on = None


def _default_columns() -> list[dict]:
    return [
        {
            "name": "待处理",
            "status_key": "needs_triage",
            "statuses": sorted(statuses_in_category("todo")),
            "sort_order": 0,
        },
        {
            "name": "进行中",
            "status_key": "in_progress",
            "statuses": ["in_progress"],
            "sort_order": 1,
            "wip_limit": 5,
        },
        {
            "name": "待验证",
            "status_key": "needs_validation",
            "statuses": ["needs_validation"],
            "sort_order": 2,
            "wip_limit": 3,
        },
        {
            "name": "完成",
            "status_key": "done",
            "statuses": sorted(statuses_in_category("done")),
            "sort_order": 3,
            "is_done_column": 1,
        },
    ]


def upgrade() -> None:
    op.add_column(
        "kanban_columns",
        sa.Column("statuses", sa.JSON(), nullable=True),
    )
    connection = op.get_bind()
    projects_without_board = connection.execute(
        sa.text(
            "SELECT p.id FROM projects p "
            "WHERE NOT EXISTS "
            "(SELECT 1 FROM kanban_boards b WHERE b.project_id = p.id)"
        )
    ).fetchall()
    for (project_id,) in projects_without_board:
        # Generate ids in Python: randomblob() is SQLite-only and this
        # backfill must also run on PostgreSQL (PG migration-chain test).
        # GUID renders as a native PG uuid column, so params must be
        # dash-form there; SQLite stores CHAR(32) hex, matching existing rows.
        on_postgres = connection.dialect.name == "postgresql"
        project_key = (
            str(project_id) if on_postgres else uuid.UUID(str(project_id)).hex
        )
        new_board_id = str(uuid.uuid4()) if on_postgres else uuid.uuid4().hex
        connection.execute(
            sa.text(
                "INSERT INTO kanban_boards "
                "(id, project_id, name, description, board_type, is_active, "
                "show_cycle_time, show_lead_time, show_throughput, show_cfd, "
                "created_at, updated_at) "
                "VALUES (:board_id, :project_id, :name, "
                ":description, 'project', :flag, :flag, :flag, :flag, :flag, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {
                "board_id": new_board_id,
                "project_id": project_key,
                "name": "默认看板",
                "description": "项目创建时自动生成的默认看板",
                "flag": True,
            },
        )
        board_id = new_board_id
        for col in _default_columns():
            connection.execute(
                sa.text(
                    "INSERT INTO kanban_columns "
                    "(id, board_id, name, status_key, statuses, wip_limit, "
                    "sort_order, is_done_column, is_blocked_column, "
                    "created_at, updated_at) "
                    "VALUES (:column_id, :board_id, :name, "
                    ":status_key, :statuses, :wip_limit, :sort_order, "
                    ":is_done_column, :not_blocked, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {
                    "column_id": (
                        str(uuid.uuid4()) if on_postgres else uuid.uuid4().hex
                    ),
                    "board_id": board_id,
                    "name": col["name"],
                    "status_key": col["status_key"],
                    "statuses": json.dumps(col["statuses"]),
                    "wip_limit": col.get("wip_limit"),
                    "sort_order": col["sort_order"],
                    "is_done_column": bool(col.get("is_done_column", 0)),
                    "not_blocked": False,
                },
            )


def downgrade() -> None:
    op.drop_column("kanban_columns", "statuses")
