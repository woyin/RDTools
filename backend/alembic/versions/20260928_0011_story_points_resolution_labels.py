"""Story points, resolution and labels for work items (JR-M03).

- ``work_items.story_points``: nullable float (>= 0 enforced at the API layer).
- ``work_items.resolution``: nullable string (done / wont_do / duplicate /
  cannot_reproduce / obsolete), auto-managed around done-class statuses.
- ``labels``: project-scoped labels, unique per (project, lowercased name).
- ``work_item_labels``: association table.
- Backfill: legacy ``work_items.tags`` free text is split into labels per
  project (separators: comma / semicolon / CJK comma / newline; whitespace
  trimmed; duplicates deduplicated case-insensitively). Managed structured
  tags (``key:value``) stay metadata and are not migrated. The ``tags``
  column is NOT removed — rollback per the task card keeps it restorable.
"""

import re
import uuid

from alembic import op
import sqlalchemy as sa

import app.core.types


revision = "20260928_0011"
down_revision = "20260928_0010"
branch_labels = None
depends_on = None

TAG_SPLIT_RE = re.compile(r"[,;，；\n]+")


def _find_label_id(connection, project_id, name_lower: str):
    return connection.execute(
        sa.text("SELECT id FROM labels WHERE project_id = :pid AND name_lower = :nl"),
        {"pid": project_id, "nl": name_lower},
    ).scalar()


def upgrade() -> None:
    op.add_column(
        "work_items", sa.Column("story_points", sa.Float(), nullable=True)
    )
    op.add_column(
        "work_items", sa.Column("resolution", sa.String(length=30), nullable=True)
    )

    op.create_table(
        "labels",
        sa.Column("id", app.core.types.GUID(), primary_key=True),
        sa.Column(
            "project_id",
            app.core.types.GUID(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("name_lower", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "project_id", "name_lower", name="uq_labels_project_name_lower"
        ),
    )
    op.create_index("ix_labels_project_id", "labels", ["project_id"])
    op.create_table(
        "work_item_labels",
        sa.Column(
            "work_item_id",
            app.core.types.GUID(),
            sa.ForeignKey("work_items.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "label_id",
            app.core.types.GUID(),
            sa.ForeignKey("labels.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )

    # Backfill: legacy free-text tags -> labels, no data loss for plain tags.
    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            "SELECT id, project_id, tags FROM work_items "
            "WHERE tags IS NOT NULL AND project_id IS NOT NULL "
            "ORDER BY project_id, created_at, id"
        )
    ).fetchall()

    label_cache: dict = {}
    migrated_items = 0
    for row in rows:
        seen: dict = {}
        for chunk in TAG_SPLIT_RE.split(row.tags):
            token = chunk.strip()
            # Tokens containing ":" are managed structured tags (value_maps /
            # requirements services); they stay metadata in the tags column.
            if not token or ":" in token:
                continue
            key = token.lower()[:100]
            if key in seen:
                continue
            seen[key] = token
            label_id = label_cache.get((row.project_id, key))
            if label_id is None:
                label_id = _find_label_id(connection, row.project_id, key)
                if label_id is None:
                    connection.execute(
                        sa.text(
                            "INSERT INTO labels (id, project_id, name, name_lower) "
                            "VALUES (:id, :pid, :name, :nl)"
                        ),
                        {
                            "id": str(uuid.uuid4()),
                            "pid": row.project_id,
                            "name": token[:100],
                            "nl": key,
                        },
                    )
                    label_id = _find_label_id(connection, row.project_id, key)
                label_cache[(row.project_id, key)] = label_id
            exists = connection.execute(
                sa.text(
                    "SELECT 1 FROM work_item_labels "
                    "WHERE work_item_id = :wid AND label_id = :lid"
                ),
                {"wid": row.id, "lid": label_id},
            ).scalar()
            if exists is None:
                connection.execute(
                    sa.text(
                        "INSERT INTO work_item_labels (work_item_id, label_id) "
                        "VALUES (:wid, :lid)"
                    ),
                    {"wid": row.id, "lid": label_id},
                )
        if seen:
            migrated_items += 1

    print(
        f"[work-item-labels] tags 迁移完成：扫描 {len(rows)} 条带 tags 的事项，"
        f"其中 {migrated_items} 条生成了标签；结构化托管标签（key:value）保留在 tags 列，"
        "未迁移到 labels。tags 列未删除。"
    )


def downgrade() -> None:
    op.drop_table("work_item_labels")
    op.drop_index("ix_labels_project_id", table_name="labels")
    op.drop_table("labels")
    op.drop_column("work_items", "resolution")
    op.drop_column("work_items", "story_points")
