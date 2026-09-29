"""Sprint items become pure membership of work items (JR-M09).

- Every ``sprint_items`` row must reference a ``work_item_id``: rows with a
  NULL link are converted into ``type='task'`` work items (title,
  description, story points, assignee, created/updated timestamps and a
  status-mapped workflow state are preserved; the historical project key is
  recorded via ``work_item_key_aliases``).
- A work item may only sit in one planning/active sprint at a time: when the
  data violates this, the membership in the *latest* sprint (by
  ``created_at, id``) is kept and the others are removed (printed counts).
  Exact duplicates within one sprint keep their latest row too, satisfying
  the new unique constraint.
- The standalone columns (``item_type``, ``title``, ``description``,
  ``status``, ``story_points``) are dropped; board state, points and text
  now come from the linked work item.
- ``work_item_id`` becomes NOT NULL and ``(sprint_id, work_item_id)`` gains
  a unique constraint.

Downgrade restores the dropped columns backfilled from the linked work
items; work items created by the upgrade are intentionally kept.
"""

import uuid

from alembic import op
import sqlalchemy as sa

revision = "20260928_0018"
down_revision = "20260928_0017"
branch_labels = None
depends_on = None


# sprint_items.status -> work_items.status
_SPRINT_ITEM_STATUS_MAP = {
    "todo": "ready_for_planning",
    "in_progress": "in_progress",
    "in_review": "needs_validation",
    "done": "done",
}

# work_items.status -> sprint_items.status (downgrade)
_WORK_ITEM_STATUS_REVERSE_MAP = {
    "needs_triage": "todo",
    "needs_review": "todo",
    "ready_for_planning": "todo",
    "in_progress": "in_progress",
    "needs_validation": "in_review",
    "done": "done",
    "closed": "done",
}


def _new_id(bind) -> str:
    # Raw sa.text() params bypass the GUID TypeDecorator: PostgreSQL maps
    # GUID to a native uuid column and rejects 32-char hex without hyphens,
    # while the SQLite CHAR(32) storage expects them (same fix as 0013).
    if bind.dialect.name == "postgresql":
        return str(uuid.uuid4())
    return uuid.uuid4().hex


def _convert_orphans(bind) -> int:
    """Create a task work item for every sprint item without a link."""

    rows = bind.execute(sa.text(
        """
        SELECT si.id, si.title, si.description, si.status, si.assignee_id,
               si.story_points, si.created_at, si.updated_at,
               s.project_id
        FROM sprint_items si
        JOIN sprints s ON s.id = si.sprint_id
        WHERE si.work_item_id IS NULL
        ORDER BY s.project_id, si.created_at, si.id
        """
    )).mappings().all()
    if not rows:
        return 0

    counters = {
        row["project_id"]: row["next_number"]
        for row in bind.execute(sa.text(
            "SELECT id AS project_id, next_work_item_number AS next_number "
            "FROM projects"
        )).mappings()
    }
    keys = {
        row["id"]: row["key"]
        for row in bind.execute(sa.text("SELECT id, key FROM projects")).mappings()
    }
    max_ranks: dict[object, str | None] = {
        row["project_id"]: row["max_rank"]
        for row in bind.execute(sa.text(
            "SELECT project_id, MAX(rank) AS max_rank FROM work_items "
            "WHERE project_id IS NOT NULL GROUP BY project_id"
        )).mappings()
    }

    from app.work_items.ranking import increment

    converted = 0
    for item in rows:
        project_id = item["project_id"]
        ts_now = item["updated_at"]
        reporter_id = item["assignee_id"]
        if reporter_id is None:
            reporter_id = bind.execute(sa.text(
                "SELECT owner_id FROM projects WHERE id = :p"
            ), {"p": project_id}).scalar()

        number = counters.get(project_id, 1)
        counters[project_id] = number + 1
        new_rank = increment(max_ranks.get(project_id) or "")
        max_ranks[project_id] = new_rank

        work_item_id = _new_id(bind)
        bind.execute(sa.text(
            """
            INSERT INTO work_items
                (id, project_id, number, rank, title, description, type,
                 status, priority, revision, owner_id, reporter_id, story_points,
                 source_summary, created_at, updated_at)
            VALUES
                (:id, :project_id, :number, :rank, :title, :description,
                 'task', :status, 'medium', 1, :owner_id, :reporter_id, :story_points,
                 'sprint_item_migration', :created_at, :updated_at)
            """
        ), {
            "id": work_item_id,
            "project_id": project_id,
            "number": number,
            "rank": new_rank,
            "title": item["title"],
            "description": item["description"],
            "status": _SPRINT_ITEM_STATUS_MAP.get(item["status"], "ready_for_planning"),
            "owner_id": item["assignee_id"],
            "reporter_id": reporter_id,
            "story_points": item["story_points"],
            "created_at": item["created_at"],
            "updated_at": item["updated_at"],
        })

        alias = f"{keys.get(project_id, 'ITEM')}-{number}"
        bind.execute(sa.text(
            "INSERT INTO work_item_key_aliases (id, key, work_item_id, "
            "created_at, updated_at) VALUES (:id, :k, :w, :ts, :ts)"
        ), {"id": _new_id(bind), "k": alias, "w": work_item_id, "ts": ts_now})

        bind.execute(sa.text(
            "UPDATE sprint_items SET work_item_id = :w WHERE id = :si"
        ), {"w": work_item_id, "si": item["id"]})
        converted += 1

    for pid, next_number in counters.items():
        bind.execute(sa.text(
            "UPDATE projects SET next_work_item_number = :n WHERE id = :pid"
        ), {"n": next_number, "pid": pid})

    return converted


def _dedupe_memberships(bind) -> tuple[int, int]:
    """Keep the latest membership row per (work item, sprint) and per
    (work item, planning/active sprints). Returns (dupes, conflicts)."""

    dupes = 0
    rows = bind.execute(sa.text(
        """
        SELECT id FROM sprint_items
        WHERE id NOT IN (
            SELECT id FROM (
                SELECT id, ROW_NUMBER() OVER (
                    PARTITION BY sprint_id, work_item_id
                    ORDER BY created_at DESC, id DESC
                ) AS rn
                FROM sprint_items
            ) ranked WHERE rn = 1
        )
        """
    )).scalars().all()
    for row_id in rows:
        bind.execute(sa.text("DELETE FROM sprint_items WHERE id = :i"), {"i": row_id})
        dupes += 1

    conflicts = 0
    rows = bind.execute(sa.text(
        """
        SELECT id FROM sprint_items
        WHERE work_item_id IN (
            SELECT wi.work_item_id
            FROM sprint_items wi
            JOIN sprints s ON s.id = wi.sprint_id
            WHERE s.status IN ('planning', 'active')
            GROUP BY wi.work_item_id
            HAVING COUNT(*) > 1
        ) AND id NOT IN (
            SELECT keeper_id FROM (
                SELECT wi.id AS keeper_id, ROW_NUMBER() OVER (
                    PARTITION BY wi.work_item_id
                    ORDER BY s.created_at DESC, s.id DESC, wi.created_at DESC, wi.id DESC
                ) AS rn
                FROM sprint_items wi
                JOIN sprints s ON s.id = wi.sprint_id
                WHERE s.status IN ('planning', 'active')
            ) ranked WHERE rn = 1
        )
        """
    )).scalars().all()
    for row_id in rows:
        bind.execute(sa.text("DELETE FROM sprint_items WHERE id = :i"), {"i": row_id})
        conflicts += 1

    return dupes, conflicts


def upgrade() -> None:
    bind = op.get_bind()

    converted = _convert_orphans(bind)
    dupes, conflicts = _dedupe_memberships(bind)
    print(
        f"[sprint-item-membership] converted={converted} "
        f"duplicates_removed={dupes} conflicts_removed={conflicts}"
    )

    with op.batch_alter_table("sprint_items") as batch:
        batch.alter_column(
            "work_item_id", existing_type=sa.String(length=32), nullable=False
        )
        batch.drop_column("story_points")
        batch.drop_column("status")
        batch.drop_column("description")
        batch.drop_column("title")
        batch.drop_column("item_type")
        batch.create_unique_constraint(
            "uq_sprint_item_sprint_work_item", ["sprint_id", "work_item_id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("sprint_items") as batch:
        batch.drop_constraint("uq_sprint_item_sprint_work_item", type_="unique")
        batch.add_column(sa.Column("item_type", sa.String(length=50),
                                   nullable=False, server_default="task"))
        batch.add_column(sa.Column("title", sa.String(length=500),
                                   nullable=False, server_default=""))
        batch.add_column(sa.Column("description", sa.Text(), nullable=True))
        batch.add_column(sa.Column("status", sa.String(length=50),
                                   nullable=False, server_default="todo"))
        batch.add_column(sa.Column("story_points", sa.Integer(), nullable=True))
        batch.alter_column(
            "work_item_id", existing_type=sa.String(length=32), nullable=True
        )

    bind = op.get_bind()
    rows = bind.execute(sa.text(
        """
        SELECT si.id, wi.title, wi.description, wi.status, wi.story_points,
               wi.type, wi.requirement_kind
        FROM sprint_items si
        JOIN work_items wi ON wi.id = si.work_item_id
        """
    )).mappings().all()
    for row in rows:
        if row["type"] == "bug":
            item_type = "bug"
        elif row["requirement_kind"]:
            item_type = "requirement"
        else:
            item_type = "task"
        bind.execute(sa.text(
            """
            UPDATE sprint_items
            SET title = :title, description = :description, status = :status,
                story_points = :story_points, item_type = :item_type
            WHERE id = :id
            """
        ), {
            "title": row["title"] or "",
            "description": row["description"],
            "status": _WORK_ITEM_STATUS_REVERSE_MAP.get(row["status"], "todo"),
            "story_points": int(row["story_points"] or 0) or None,
            "item_type": item_type,
            "id": row["id"],
        })

    with op.batch_alter_table("sprint_items") as batch:
        batch.alter_column("item_type", server_default=None)
        batch.alter_column("title", server_default=None)
        batch.alter_column("status", server_default=None)
