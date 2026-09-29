"""work item type hierarchy (epic / story / subtask) legacy report

Revision ID: 20260928_0010
Revises: 20260928_0009
Create Date: 2026-09-28

JR-M02. ``work_items.type`` is a VARCHAR in every dialect, so the new
enum values need no schema change. What this revision does:

- upgrade: scan existing rows and *report* hierarchy violations
  (epic-with-parent, parentless-or-misparented subtask, non-epic parents,
  cycles) to the migration output. Legacy data is never modified and the
  migration never fails — reads keep working.
- downgrade: the rollback step required by the task card — every item of
  the new types is folded back to ``task`` before the enum values
  disappear with the code that introduced them.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20260928_0010"
down_revision: Union[str, None] = "20260928_0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

REPORT_PREFIX = "[work-item-hierarchy]"


def _find_cycle(chain: dict[str, str | None], start: str) -> list[str] | None:
    """Return the node ids forming a parent chain cycle from ``start``."""

    seen: list[str] = []
    cursor: str | None = start
    while cursor is not None and cursor in chain:
        if cursor in seen:
            return seen[seen.index(cursor):]
        seen.append(cursor)
        cursor = chain[cursor]
    return None


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, title, type, parent_id FROM work_items")
    ).fetchall()
    by_id = {str(row.id): row for row in rows}
    parent_chain: dict[str, str | None] = {
        str(row.id): (str(row.parent_id) if row.parent_id is not None else None)
        for row in rows
    }

    violations = 0

    def report(item_id: str, title: str, message: str) -> None:
        nonlocal violations
        violations += 1
        print(
            f"{REPORT_PREFIX} 存量不合规事项 id={item_id} title={title!r}: {message}"
        )

    for row in rows:
        item_type = row.type
        parent_id = row.parent_id
        parent = by_id.get(str(parent_id)) if parent_id is not None else None
        parent_type = parent.type if parent is not None else None

        if item_type == "epic" and parent_id is not None:
            report(str(row.id), row.title, "epic 不能有父事项")
        elif item_type == "subtask":
            if parent_id is None:
                report(str(row.id), row.title, "subtask 必须有父事项")
            elif parent_type in ("subtask", "epic"):
                report(
                    str(row.id),
                    row.title,
                    f"subtask 的父事项不能是 {parent_type}",
                )
        elif parent_id is not None and parent_type != "epic":
            report(
                str(row.id),
                row.title,
                f"{item_type} 的父事项只能是 epic（当前父类型 {parent_type}）",
            )

        if parent_id is not None:
            cycle = _find_cycle(parent_chain, str(row.id))
            if cycle:
                report(
                    str(row.id),
                    row.title,
                    f"父子层级成环: {' -> '.join(cycle + [cycle[0]])}",
                )

    print(
        f"{REPORT_PREFIX} 检查完成：共 {len(rows)} 条事项，"
        f"{violations} 条不合规。存量数据未修改、不影响读取；"
        "请按报告在业务侧修复层级。"
    )


def downgrade() -> None:
    # Rollback step from the task card: fold the new types back to task
    # so the pre-epic code keeps reading valid rows.
    op.execute(
        sa.text(
            "UPDATE work_items SET type = 'task' "
            "WHERE type IN ('epic', 'story', 'subtask')"
        )
    )
