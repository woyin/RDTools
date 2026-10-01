"""Map legacy Gantt rows to canonical work items and milestones.

Revision ID: 20261001_0027
Revises: 20261001_0026
Create Date: 2026-10-01
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict, deque
from datetime import date, datetime, time

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID

revision = "20261001_0027"
down_revision = "20261001_0026"
branch_labels = None
depends_on = None


_TASK_STATUSES = {
    "not_started": "needs_triage",
    "in_progress": "in_progress",
    "completed": "done",
    "on_hold": "needs_review",
    "cancelled": "closed",
}


def _new_id(bind) -> str:
    return str(uuid.uuid4()) if bind.dialect.name == "postgresql" else uuid.uuid4().hex


def _iso_date(value) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _has_path(edges: dict[object, set[object]], start, target) -> bool:
    pending = deque([start])
    seen = set()
    while pending:
        node = pending.popleft()
        if node == target:
            return True
        if node in seen:
            continue
        seen.add(node)
        pending.extend(edges.get(node, ()))
    return False


def _map_tasks(bind) -> dict[object, dict[str, object]]:
    rows = bind.execute(sa.text("SELECT * FROM gantt_tasks ORDER BY project_id, created_at, id")).mappings().all()
    projects = {
        row["id"]: row
        for row in bind.execute(sa.text("SELECT id, key, owner_id, next_work_item_number FROM projects")).mappings()
    }
    existing_items = {
        row["id"]: row
        for row in bind.execute(sa.text("SELECT id, project_id FROM work_items")).mappings()
    }
    existing_milestones = {
        row["id"]: row
        for row in bind.execute(sa.text("SELECT id, project_id FROM milestones")).mappings()
    }
    max_numbers = {
        row["project_id"]: int(row["max_number"] or 0)
        for row in bind.execute(sa.text(
            "SELECT project_id, MAX(number) AS max_number FROM work_items "
            "WHERE project_id IS NOT NULL GROUP BY project_id"
        )).mappings()
    }
    counters = {
        project_id: max(row["next_work_item_number"], max_numbers.get(project_id, 0) + 1)
        for project_id, row in projects.items()
    }
    task_map: dict[object, dict[str, object]] = {}
    counts = defaultdict(int)

    for row in rows:
        project_id = row["project_id"]
        notes: list[str] = []
        target_type: str | None = None
        target_id = None
        mapping_status = "mapped"

        linked_type = row["linked_entity_type"]
        linked_id = row["linked_entity_id"]
        if row["task_type"] not in {"task", "summary", "milestone"}:
            notes.append(f"未知甘特任务类型 {row['task_type']} 按普通事项映射")
        if linked_type == "work_item" and linked_id is not None:
            existing = existing_items.get(linked_id)
            if existing is not None and existing["project_id"] == project_id:
                target_type, target_id = "work_item", linked_id
                notes.append("保留已有事项关联")
            else:
                mapping_status = "unmapped"
                notes.append("关联事项不存在或不属于此项目；旧甘特行保留兼容读取")
        elif linked_type == "milestone" and linked_id is not None:
            existing = existing_milestones.get(linked_id)
            if existing is not None and existing["project_id"] == project_id:
                target_type, target_id = "milestone", linked_id
                notes.append("保留已有里程碑关联")
            else:
                mapping_status = "unmapped"
                notes.append("关联里程碑不存在或不属于此项目；旧甘特行保留兼容读取")
        elif linked_type is not None and linked_type not in {"work_item", "milestone"}:
            notes.append(f"保留未识别的旧关联类型 {linked_type}")

        if target_type is None and mapping_status != "unmapped":
            task_type = row["task_type"]
            if task_type == "milestone":
                existing = existing_milestones.get(row["id"])
                if existing is not None and existing["project_id"] != project_id:
                    mapping_status = "unmapped"
                    notes.append("旧 id 与其他项目里程碑冲突；旧甘特行保留兼容读取")
                else:
                    due_date = _iso_date(row["end_date"])
                    if row["end_date"] and due_date is None:
                        notes.append("里程碑日期格式无法识别，日期留空")
                    if existing is None:
                        status = "completed" if row["status"] == "completed" else (
                            "in_progress" if row["status"] == "in_progress" else "open"
                        )
                        bind.execute(sa.text(
                            "INSERT INTO milestones (id, project_id, name, description, status, "
                            "due_date, completed_at, created_at, updated_at) "
                            "VALUES (:id, :project_id, :name, :description, :status, "
                            ":due_date, NULL, :created_at, :updated_at)"
                        ), {
                            "id": row["id"], "project_id": project_id,
                            "name": row["title"], "description": row["description"],
                            "status": status,
                            "due_date": datetime.combine(due_date, time.min) if due_date else None,
                            "created_at": row["created_at"], "updated_at": row["updated_at"],
                        })
                    else:
                        notes.append("旧 id 已对应同项目里程碑")
                    target_type, target_id = "milestone", row["id"]
            else:
                existing = existing_items.get(row["id"])
                if existing is not None:
                    if existing["project_id"] == project_id:
                        target_type, target_id = "work_item", row["id"]
                        notes.append("旧 id 已对应同项目事项")
                    else:
                        mapping_status = "unmapped"
                        notes.append("旧 id 与其他项目事项冲突；旧甘特行保留兼容读取")
                else:
                    start_date = _iso_date(row["start_date"])
                    due_date = _iso_date(row["end_date"])
                    if row["start_date"] and start_date is None:
                        notes.append("开始日期格式无法识别，开始日期留空")
                    if row["end_date"] and due_date is None:
                        notes.append("截止日期格式无法识别，截止日期留空")
                    if start_date and due_date and start_date > due_date:
                        start_date = due_date = None
                        notes.append("开始日期晚于截止日期；两端日期留空，旧值保留在甘特行")
                    project = projects.get(project_id)
                    if project is None:
                        mapping_status = "unmapped"
                        notes.append("所属项目不存在；旧甘特行保留兼容读取")
                    else:
                        number = counters.get(project_id, 1)
                        alias = f"{project['key']}-{number}"
                        while bind.execute(sa.text(
                            "SELECT 1 FROM work_item_key_aliases WHERE key = :key"
                        ), {"key": alias}).first():
                            number += 1
                            alias = f"{project['key']}-{number}"
                        counters[project_id] = number + 1
                        owner_id = row["assignee_id"]
                        if owner_id is not None:
                            user = bind.execute(sa.text(
                                "SELECT is_active, user_kind FROM users WHERE id = :id"
                            ), {"id": owner_id}).mappings().first()
                            member = bind.execute(sa.text(
                                "SELECT 1 FROM project_members WHERE project_id = :project_id "
                                "AND user_id = :user_id"
                            ), {"project_id": project_id, "user_id": owner_id}).first()
                            if (
                                user is None
                                or not user["is_active"]
                                or user["user_kind"] == "agent"
                                or (owner_id != project["owner_id"] and member is None)
                            ):
                                owner_id = None
                                notes.append("旧执行者不是有效项目人类成员，负责人留空")
                        status = _TASK_STATUSES.get(row["status"], "needs_triage")
                        if row["status"] not in _TASK_STATUSES:
                            notes.append(f"未知旧状态 {row['status']} 映射为待整理")
                        try:
                            progress = float(row["progress"] or 0.0)
                        except (TypeError, ValueError):
                            progress = 0.0
                            notes.append("旧进度格式无法识别，进度归零")
                        if not math.isfinite(progress):
                            progress = 0.0
                            notes.append("旧进度不是有限数值，进度归零")
                        progress = min(1.0, max(0.0, progress))
                        bind.execute(sa.text(
                            "INSERT INTO work_items (id, project_id, number, title, description, "
                            "type, status, priority, revision, owner_id, reporter_id, start_date, "
                            "due_date, completion_percentage, source_summary, created_at, updated_at) "
                            "VALUES (:id, :project_id, :number, :title, :description, 'task', "
                            ":status, 'medium', 1, :owner_id, NULL, :start_date, :due_date, "
                            ":completion, 'gantt_migration', :created_at, :updated_at)"
                        ), {
                            "id": row["id"], "project_id": project_id, "number": number,
                            "title": row["title"], "description": row["description"],
                            "status": status, "owner_id": owner_id,
                            "start_date": start_date, "due_date": due_date,
                            "completion": round(progress * 100, 2),
                            "created_at": row["created_at"], "updated_at": row["updated_at"],
                        })
                        bind.execute(sa.text(
                            "INSERT INTO work_item_key_aliases (id, key, work_item_id, created_at, updated_at) "
                            "VALUES (:id, :key, :work_item_id, :created_at, :updated_at)"
                        ), {
                            "id": _new_id(bind), "key": alias, "work_item_id": row["id"],
                            "created_at": row["created_at"], "updated_at": row["updated_at"],
                        })
                        existing_items[row["id"]] = {"id": row["id"], "project_id": project_id}
                        target_type, target_id = "work_item", row["id"]
                        if task_type == "summary" or row["parent_id"] is not None:
                            notes.append("旧 summary/parent 层级仅保留在甘特兼容记录，未改写事项层级")

        if mapping_status == "mapped" and notes:
            mapping_status = "mapped_with_notes"
        mapping = {
            "project_id": project_id,
            "legacy_task_id": row["id"],
            "target_entity_type": target_type,
            "target_entity_id": target_id,
            "mapping_status": mapping_status,
            "notes": "；".join(notes) or None,
        }
        bind.execute(sa.text(
            "INSERT INTO gantt_task_mappings (id, project_id, legacy_task_id, target_entity_type, "
            "target_entity_id, mapping_status, notes, created_at, updated_at) "
            "VALUES (:id, :project_id, :legacy_task_id, :target_entity_type, :target_entity_id, "
            ":mapping_status, :notes, :created_at, :updated_at)"
        ), {"id": _new_id(bind), **mapping, "created_at": row["created_at"], "updated_at": row["updated_at"]})
        task_map[row["id"]] = mapping
        counts[mapping_status] += 1

    for project_id, next_number in counters.items():
        bind.execute(sa.text(
            "UPDATE projects SET next_work_item_number = :next_number WHERE id = :project_id"
        ), {"next_number": next_number, "project_id": project_id})

    print(
        "[gantt-task-migration] "
        f"mapped={counts['mapped']} with_notes={counts['mapped_with_notes']} "
        f"unmapped={counts['unmapped']}"
    )
    return task_map


def _map_dependencies(bind, task_map: dict[object, dict[str, object]]) -> None:
    rows = bind.execute(sa.text(
        "SELECT d.*, p.project_id AS predecessor_project_id, "
        "s.project_id AS successor_project_id "
        "FROM gantt_dependencies d "
        "JOIN gantt_tasks p ON p.id = d.predecessor_id "
        "JOIN gantt_tasks s ON s.id = d.successor_id "
        "ORDER BY d.created_at, d.id"
    )).mappings().all()
    project_edges: dict[object, dict[object, set[object]]] = defaultdict(lambda: defaultdict(set))
    for row in bind.execute(sa.text(
        "SELECT source_id, target_id, link_type FROM work_item_links "
        "WHERE link_type IN ('blocks', 'blocked_by')"
    )).mappings():
        blocker_id, dependent_id = (
            (row["source_id"], row["target_id"])
            if row["link_type"] == "blocks"
            else (row["target_id"], row["source_id"])
        )
        source_project = bind.execute(sa.text(
            "SELECT project_id FROM work_items WHERE id = :id"
        ), {"id": blocker_id}).scalar()
        project_edges[source_project][blocker_id].add(dependent_id)
    counts = defaultdict(int)

    for row in rows:
        pred = task_map.get(row["predecessor_id"])
        succ = task_map.get(row["successor_id"])
        pred_id = pred.get("target_entity_id") if pred else None
        succ_id = succ.get("target_entity_id") if succ else None
        status = "compatibility_only"
        link_id = None
        notes = []
        if (
            pred is None or succ is None
            or pred.get("target_entity_type") != "work_item"
            or succ.get("target_entity_type") != "work_item"
            or pred.get("mapping_status") == "unmapped"
            or succ.get("mapping_status") == "unmapped"
            or row["predecessor_project_id"] != row["successor_project_id"]
        ):
            notes.append("两端未映射为同项目事项；旧甘特依赖保留兼容读取")
        elif row["dep_type"] != "finish_to_start" or row["lag_days"] != 0:
            notes.append(
                f"旧约束 {row['dep_type']} / lag {row['lag_days']} 暂不支持阻塞投影；原关系保留"
            )
        else:
            project_id = row["predecessor_project_id"]
            edges = project_edges[project_id]
            existing = bind.execute(sa.text(
                "SELECT id FROM work_item_links WHERE source_id = :source AND target_id = :target "
                "AND link_type = 'blocks'"
            ), {"source": pred_id, "target": succ_id}).scalar()
            if existing is not None:
                link_id = existing
                status = "projected"
                notes.append("复用已有事项阻塞关系")
            elif pred_id == succ_id or _has_path(edges, succ_id, pred_id):
                notes.append("旧关系会产生自依赖或阻塞环；保留为兼容甘特依赖")
            else:
                link_id = row["id"]
                collision = bind.execute(sa.text(
                    "SELECT 1 FROM work_item_links WHERE id = :id"
                ), {"id": link_id}).first()
                if collision:
                    link_id = _new_id(bind)
                bind.execute(sa.text(
                    "INSERT INTO work_item_links (id, source_id, target_id, link_type, created_at, updated_at) "
                    "VALUES (:id, :source, :target, 'blocks', :created_at, :updated_at)"
                ), {
                    "id": link_id, "source": pred_id, "target": succ_id,
                    "created_at": row["created_at"], "updated_at": row["updated_at"],
                })
                edges[pred_id].add(succ_id)
                status = "projected"
        bind.execute(sa.text(
            "INSERT INTO gantt_dependency_mappings (id, project_id, legacy_dependency_id, "
            "work_item_link_id, mapping_status, notes, created_at, updated_at) "
            "VALUES (:id, :project_id, :legacy_dependency_id, :work_item_link_id, "
            ":mapping_status, :notes, :created_at, :updated_at)"
        ), {
            "id": _new_id(bind), "project_id": row["predecessor_project_id"],
            "legacy_dependency_id": row["id"], "work_item_link_id": link_id,
            "mapping_status": status, "notes": "；".join(notes) or None,
            "created_at": row["created_at"], "updated_at": row["updated_at"],
        })
        counts[status] += 1

    print(
        "[gantt-dependency-migration] "
        f"projected={counts['projected']} compatibility_only={counts['compatibility_only']}"
    )


def upgrade() -> None:
    with op.batch_alter_table("work_items") as batch:
        batch.add_column(sa.Column("milestone_id", GUID(), nullable=True))
        batch.create_foreign_key(
            "fk_work_items_milestone_id_milestones",
            "milestones",
            ["milestone_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_work_items_milestone_id", ["milestone_id"])

    op.create_table(
        "gantt_task_mappings",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("project_id", GUID(), nullable=False),
        sa.Column("legacy_task_id", GUID(), nullable=False),
        sa.Column("target_entity_type", sa.String(30), nullable=True),
        sa.Column("target_entity_id", GUID(), nullable=True),
        sa.Column("mapping_status", sa.String(30), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["legacy_task_id"], ["gantt_tasks.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("legacy_task_id", name="uq_gantt_task_mapping_legacy"),
    )
    op.create_index(
        "ix_gantt_task_mappings_project_status",
        "gantt_task_mappings",
        ["project_id", "mapping_status"],
    )
    op.create_table(
        "gantt_dependency_mappings",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("project_id", GUID(), nullable=False),
        sa.Column("legacy_dependency_id", GUID(), nullable=False),
        sa.Column("work_item_link_id", GUID(), nullable=True),
        sa.Column("mapping_status", sa.String(30), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["legacy_dependency_id"], ["gantt_dependencies.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["work_item_link_id"], ["work_item_links.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("legacy_dependency_id", name="uq_gantt_dependency_mapping_legacy"),
    )
    op.create_index(
        "ix_gantt_dependency_mappings_project_status",
        "gantt_dependency_mappings",
        ["project_id", "mapping_status"],
    )

    bind = op.get_bind()
    task_map = _map_tasks(bind)
    _map_dependencies(bind, task_map)


def downgrade() -> None:
    bind = op.get_bind()
    mapped_count = bind.scalar(sa.text(
        "SELECT (SELECT COUNT(*) FROM gantt_task_mappings) + "
        "(SELECT COUNT(*) FROM gantt_dependency_mappings)"
    ))
    if mapped_count:
        raise RuntimeError(
            "Cannot drop legacy Gantt mappings after migration; reconcile or forward-fix "
            "canonical WorkItem/Milestone data first."
        )
    op.drop_index("ix_gantt_dependency_mappings_project_status", table_name="gantt_dependency_mappings")
    op.drop_table("gantt_dependency_mappings")
    op.drop_index("ix_gantt_task_mappings_project_status", table_name="gantt_task_mappings")
    op.drop_table("gantt_task_mappings")
    with op.batch_alter_table("work_items") as batch:
        batch.drop_index("ix_work_items_milestone_id")
        batch.drop_constraint("fk_work_items_milestone_id_milestones", type_="foreignkey")
        batch.drop_column("milestone_id")
