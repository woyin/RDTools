"""Requirement merge into work items (JR-M08): structure + data migration.

- Creates ``legacy_id_map`` (shared by JR-M05) and five WorkItem columns
  (``requirement_kind``, ``business_value``, ``value_outcome``,
  ``value_metric``, ``stakeholder``).
- Migrates every ``requirements`` row into a WorkItem (new or the already
  linked one), recording ``(entity_type='requirement', legacy_id)`` in
  ``legacy_id_map``.  Re-running the migration is a no-op for rows that
  already have a mapping (idempotency).
- Backfills ``test_cases`` / ``test_case_drafts`` / ``sprint_items``
  ``work_item_id`` from the mapping where still NULL.  The ``requirement_id``
  columns themselves are dropped in 20260928_0015 together with the
  ``requirements`` table (after coverage is asserted).

The ``requirements`` table itself is kept until 20260928_0015 (JR-M08
commit 3) so the consumer switch can ship before the data disappears.
"""

import uuid

import app.core.types
from alembic import op
import sqlalchemy as sa

from app.work_items.ranking import increment

revision = "20260928_0014"
down_revision = "20260928_0013"
branch_labels = None
depends_on = None

_REQUIREMENT_STATUSES = {
    "draft": ("needs_triage", None),
    "under_review": ("needs_review", None),
    "approved": ("ready_for_planning", None),
    "in_progress": ("in_progress", None),
    "implemented": ("needs_validation", None),
    "verified": ("done", "done"),
    "rejected": ("closed", "wont_do"),
}

_EPIC_KINDS = frozenset({"business", "stakeholder"})

# Requirement model comment: functional/non_functional are legacy aliases.
_KIND_ALIASES = {
    "functional": "solution_functional",
    "non_functional": "solution_non_functional",
}


def _normalize_kind(req_type: str) -> str:
    return _KIND_ALIASES.get(req_type, req_type)


def _insert_legacy_mapping(bind, legacy_id: str, work_item_id: str) -> None:
    bind.execute(
        sa.text(
            "INSERT INTO legacy_id_map (id, entity_type, legacy_id, work_item_id) "
            "VALUES (:id, 'requirement', :legacy_id, :work_item_id)"
        ),
        {"id": uuid.uuid4().hex, "legacy_id": legacy_id, "work_item_id": work_item_id},
    )


def upgrade() -> None:
    bind = op.get_bind()

    op.create_table(
        "legacy_id_map",
        sa.Column("id", app.core.types.GUID(), primary_key=True),
        sa.Column("entity_type", sa.String(50), nullable=False),
        sa.Column("legacy_id", app.core.types.GUID(), nullable=False),
        sa.Column(
            "work_item_id",
            app.core.types.GUID(),
            sa.ForeignKey("work_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("entity_type", "legacy_id", name="uq_legacy_id_map_entity_legacy"),
    )
    op.create_index("ix_legacy_id_map_entity_type", "legacy_id_map", ["entity_type"])
    op.create_index("ix_legacy_id_map_work_item_id", "legacy_id_map", ["work_item_id"])

    op.add_column("work_items", sa.Column("requirement_kind", sa.String(50), nullable=True))
    op.create_index("ix_work_items_requirement_kind", "work_items", ["requirement_kind"])
    op.add_column("work_items", sa.Column("business_value", sa.Text(), nullable=True))
    op.add_column("work_items", sa.Column("value_outcome", sa.String(255), nullable=True))
    op.create_index("ix_work_items_value_outcome", "work_items", ["value_outcome"])
    op.add_column("work_items", sa.Column("value_metric", sa.String(255), nullable=True))
    op.add_column("work_items", sa.Column("stakeholder", sa.String(255), nullable=True))

    _migrate_requirements(bind)
    _backfill_references(bind)


def _migrate_requirements(bind) -> None:
    rows = bind.execute(sa.text(
        """
        SELECT id, project_id, parent_id, work_item_id, title, description,
               type, priority, status, assignee_id, reporter_id,
               acceptance_criteria, notes, business_value, value_outcome,
               value_metric, stakeholder, sort_order, created_at, updated_at
        FROM requirements
        ORDER BY project_id, sort_order, created_at
        """
    )).mappings().all()

    mapped_by_legacy = {
        row["legacy_id"]: row["work_item_id"]
        for row in bind.execute(sa.text(
            "SELECT legacy_id, work_item_id FROM legacy_id_map WHERE entity_type = 'requirement'"
        )).mappings()
    }

    counters = {
        row["project_id"]: row["next_number"]
        for row in bind.execute(sa.text(
            "SELECT id AS project_id, next_work_item_number AS next_number FROM projects"
        )).mappings()
    }
    max_ranks: dict[object, str | None] = {
        row["project_id"]: row["max_rank"]
        for row in bind.execute(sa.text(
            "SELECT project_id, MAX(rank) AS max_rank FROM work_items "
            "WHERE project_id IS NOT NULL GROUP BY project_id"
        )).mappings()
    }

    report = {
        "created": 0,
        "merged": 0,
        "already_mapped": 0,
        "parent_kept": 0,
        "parent_moved_to_epic_ancestor": 0,
        "related_link_added": 0,
        "orphan_parent": 0,
    }

    # work_item id per requirement id (parents may sort after children only
    # through sort_order guarantees, so the map fills as we go).
    wi_by_req: dict[object, str] = dict(mapped_by_legacy)

    def _desc_append(existing: str | None, section: str, content: str) -> str:
        parts = [existing] if existing else []
        parts.append(f"## {section}\n\n{content}")
        return "\n\n".join(parts)

    def _kind_of(work_item_id: str) -> str | None:
        row = bind.execute(sa.text(
            "SELECT requirement_kind FROM work_items WHERE id = :id"
        ), {"id": work_item_id}).mappings().first()
        return row["requirement_kind"] if row else None

    def _ancestor_mapped_epic(req_id) -> str | None:
        """Walk up the requirement tree to the nearest mapped epic item."""
        cursor = req_id
        seen: set[object] = set()
        while cursor is not None and cursor not in seen:
            seen.add(cursor)
            ancestor = bind.execute(sa.text(
                "SELECT id, parent_id FROM requirements WHERE id = :id"
            ), {"id": cursor}).mappings().first()
            if ancestor is None:
                return None
            ancestor_wi = wi_by_req.get(ancestor["id"])
            if ancestor_wi is not None and _kind_of(ancestor_wi) in _EPIC_KINDS:
                return ancestor_wi
            cursor = ancestor["parent_id"]
        return None

    for req in rows:
        req_id = req["id"]
        if req_id in wi_by_req:
            report["already_mapped"] += 1
            continue

        kind = _normalize_kind(req["type"])
        wi_type = "epic" if kind in _EPIC_KINDS else "story"
        next_status, resolution = _REQUIREMENT_STATUSES.get(
            req["status"], ("needs_triage", None)
        )

        # ---- resolve parent mapping ----
        parent_wi_id = None
        parent_link_target = None
        if req["parent_id"] is not None:
            parent_wi_id = wi_by_req.get(req["parent_id"])
            if parent_wi_id is None:
                report["orphan_parent"] += 1
            elif _kind_of(parent_wi_id) in _EPIC_KINDS:
                report["parent_kept"] += 1
            else:
                epic_wi = _ancestor_mapped_epic(req["parent_id"])
                if epic_wi is not None:
                    parent_wi_id = epic_wi
                    parent_link_target = wi_by_req.get(req["parent_id"])
                    report["parent_moved_to_epic_ancestor"] += 1
                else:
                    parent_wi_id = None
                    parent_link_target = wi_by_req.get(req["parent_id"])
                    report["related_link_added"] += 1

        description = req["description"]
        if req["notes"]:
            description = _desc_append(description, "备注", req["notes"])

        if req["work_item_id"] is not None:
            existing = bind.execute(sa.text(
                """
                SELECT id, title, description, priority, acceptance_criteria,
                       owner_id, reporter_id
                FROM work_items WHERE id = :id
                """
            ), {"id": req["work_item_id"]}).mappings().first()
            if existing is not None:
                # Merge into the already-linked work item: fill empty fields
                # only; kind and value fields are written as-is (task card).
                updates = {
                    "requirement_kind": kind,
                    "business_value": req["business_value"],
                    "value_outcome": req["value_outcome"],
                    "value_metric": req["value_metric"],
                    "stakeholder": req["stakeholder"],
                }
                if existing["title"] is None:
                    updates["title"] = req["title"]
                if existing["priority"] is None:
                    updates["priority"] = req["priority"]
                if existing["acceptance_criteria"] is None:
                    updates["acceptance_criteria"] = req["acceptance_criteria"]
                if existing["owner_id"] is None:
                    updates["owner_id"] = req["assignee_id"]
                if existing["reporter_id"] is None:
                    updates["reporter_id"] = req["reporter_id"]
                if existing["description"] and req["description"] and existing["description"] != req["description"]:
                    updates["description"] = _desc_append(
                        existing["description"], "原需求描述", req["description"]
                    )
                elif not existing["description"] and req["description"]:
                    updates["description"] = description if req["notes"] else req["description"]
                elif req["notes"]:
                    updates["description"] = _desc_append(existing["description"], "备注", req["notes"])
                sets = ", ".join(f"{col} = :{col}" for col in updates)
                updates["id"] = existing["id"]
                bind.execute(sa.text(
                    f"UPDATE work_items SET {sets} WHERE id = :id"
                ), updates)
                work_item_id = existing["id"]
                report["merged"] += 1
                wi_by_req[req_id] = work_item_id
                _insert_legacy_mapping(bind, req_id, work_item_id)
                continue

        # ---- create a new work item ----
        project_id = req["project_id"]
        number = counters.get(project_id, 1)
        counters[project_id] = number + 1
        new_rank = increment(max_ranks.get(project_id) or "")
        max_ranks[project_id] = new_rank

        work_item_id = uuid.uuid4().hex
        bind.execute(sa.text(
            """
            INSERT INTO work_items
                (id, project_id, number, rank, parent_id, title, description,
                 type, status, revision, priority, owner_id, reporter_id,
                 acceptance_criteria, resolution, requirement_kind,
                 business_value, value_outcome, value_metric, stakeholder,
                 completion_percentage, source_summary, created_at, updated_at)
            VALUES
                (:id, :project_id, :number, :rank, :parent_id, :title,
                 :description, :type, :status, 1, :priority, :owner_id,
                 :reporter_id, :acceptance_criteria, :resolution,
                 :requirement_kind, :business_value, :value_outcome,
                 :value_metric, :stakeholder, 0, 'requirement_merge',
                 :created_at, :updated_at)
            """
        ), {
            "id": work_item_id,
            "project_id": project_id,
            "number": number,
            "rank": new_rank,
            "parent_id": parent_wi_id,
            "title": req["title"],
            "description": description,
            "type": wi_type,
            "status": next_status,
            "priority": req["priority"],
            "owner_id": req["assignee_id"],
            "reporter_id": req["reporter_id"],
            "acceptance_criteria": req["acceptance_criteria"],
            "resolution": resolution,
            "requirement_kind": kind,
            "business_value": req["business_value"],
            "value_outcome": req["value_outcome"],
            "value_metric": req["value_metric"],
            "stakeholder": req["stakeholder"],
            "created_at": req["created_at"],
            "updated_at": req["updated_at"],
        })
        report["created"] += 1
        wi_by_req[req_id] = work_item_id

        _insert_legacy_mapping(bind, req_id, work_item_id)

        if parent_link_target is not None:
            bind.execute(sa.text(
                """
                INSERT INTO work_item_links (id, source_id, target_id, link_type, created_at, updated_at)
                VALUES (:id, :source_id, :target_id, 'relates_to', :created_at, :updated_at)
                """
            ), {
                "id": uuid.uuid4().hex,
                "source_id": work_item_id,
                "target_id": parent_link_target,
                "created_at": req["created_at"],
                "updated_at": req["updated_at"],
            })

    # Persist per-project number counters.
    for project_id, next_number in counters.items():
        bind.execute(sa.text(
            "UPDATE projects SET next_work_item_number = :n WHERE id = :pid"
        ), {"n": next_number, "pid": project_id})

    print(
        f"[requirement-merge] created={report['created']} merged={report['merged']} "
        f"already_mapped={report['already_mapped']} parent_kept={report['parent_kept']} "
        f"parent_moved_to_epic_ancestor={report['parent_moved_to_epic_ancestor']} "
        f"related_link_added={report['related_link_added']} orphan_parent={report['orphan_parent']}"
    )


def _backfill_references(bind) -> None:
    for table in ("test_cases", "test_case_drafts", "sprint_items"):
        result = bind.execute(sa.text(
            f"""
            UPDATE {table}
            SET work_item_id = (
                SELECT m.work_item_id FROM legacy_id_map m
                WHERE m.entity_type = 'requirement' AND m.legacy_id = {table}.requirement_id
            )
            WHERE requirement_id IS NOT NULL AND work_item_id IS NULL
            """
        ))
        print(f"[requirement-merge] backfilled {table}.work_item_id rows={result.rowcount}")


def downgrade() -> None:
    op.drop_index("ix_work_items_value_outcome", table_name="work_items")
    op.drop_column("work_items", "stakeholder")
    op.drop_column("work_items", "value_metric")
    op.drop_column("work_items", "value_outcome")
    op.drop_column("work_items", "business_value")
    op.drop_index("ix_work_items_requirement_kind", table_name="work_items")
    op.drop_column("work_items", "requirement_kind")
    op.drop_index("ix_legacy_id_map_work_item_id", table_name="legacy_id_map")
    op.drop_index("ix_legacy_id_map_entity_type", table_name="legacy_id_map")
    op.drop_table("legacy_id_map")
