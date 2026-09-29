"""Issue merge into work items (JR-M05): structure + data migration.

- Adds three defect columns to ``work_items`` (``severity``,
  ``environment``, ``reproduction_steps``).
- Copies every ``issues`` row into a ``work_items`` row following the
  mapping recorded in ``docs/plans/2026-09-28-jira-replacement/design/
  M05-issue-mapping.md`` (see also ``_ISSUE_TYPE_MAP`` /
  ``_ISSUE_STATUS_MAP`` below), recording
  ``(entity_type='issue', legacy_id)`` in ``legacy_id_map``.
- ``issue_key`` is written to ``work_item_key_aliases`` so the historical
  key keeps resolving through ``GET /work-items/by-key/{key}``.
- Associations: ``related_work_item_id`` and ``requirement_id`` (via the
  JR-M08 legacy map) become ``relates_to`` links; ``release_id`` becomes a
  ``release_items`` row; ``sprint_id`` becomes a ``sprint_items`` row;
  ``test_case_id`` is written back onto ``test_cases.work_item_id``;
  ``ai_triage`` becomes a system comment annotated「迁移自原 AI 分诊」.
- Re-running the data migration skips already-mapped issues (idempotent).

The ``issues`` table itself is kept (JR-M06 retires the API surface).
"""

import uuid

from alembic import op
import sqlalchemy as sa

from app.work_items.ranking import increment

revision = "20260928_0016"
down_revision = "20260928_0015"
branch_labels = None
depends_on = None


# issue_type -> work_items.type ("incident" additionally gets an
# "incident" label so the provenance is not lost in the type fold).
_ISSUE_TYPE_MAP = {
    "epic": "epic",
    "story": "story",
    "task": "task",
    "bug": "bug",
    "incident": "bug",
    "improvement": "change",
}

# issue status -> (work_items.status, work_items.resolution)
_ISSUE_STATUS_MAP = {
    "open": ("needs_triage", None),
    "triaged": ("ready_for_planning", None),
    "in_progress": ("in_progress", None),
    "in_review": ("needs_validation", None),
    "resolved": ("done", "done"),
    "closed": ("closed", None),
    "reopened": ("needs_triage", None),
}

# issue status -> sprint_items.status (issues in a sprint behave like
# sprint board items; resolved/closed map to the done column).
_SPRINT_ITEM_STATUS_MAP = {
    "in_progress": "in_progress",
    "in_review": "in_review",
    "resolved": "done",
    "closed": "done",
}


def _parse_labels(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _new_id(bind) -> str:
    # Raw sa.text() params bypass the GUID TypeDecorator: PostgreSQL maps
    # GUID to a native uuid column and rejects 32-char hex without hyphens,
    # while the SQLite CHAR(32) storage expects them (same fix as 0013).
    if bind.dialect.name == "postgresql":
        return str(uuid.uuid4())
    return uuid.uuid4().hex


def _migrate_issues(bind) -> None:
    rows = bind.execute(sa.text(
        """
        SELECT id, project_id, issue_key, issue_type, summary, description,
               status, priority, severity, labels, environment,
               reproduction_steps, acceptance_criteria, story_points,
               due_date, ai_triage, requirement_id, sprint_id, test_case_id,
               release_id, assignee_id, reporter_id, related_work_item_id,
               created_at, updated_at
        FROM issues
        ORDER BY project_id, created_at, id
        """
    )).mappings().all()

    mapped_by_legacy = {
        row["legacy_id"]: row["work_item_id"]
        for row in bind.execute(sa.text(
            "SELECT legacy_id, work_item_id FROM legacy_id_map WHERE entity_type = 'issue'"
        )).mappings()
    }
    requirement_map = {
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

    report = {"created": 0, "already_mapped": 0, "links": 0, "labels": 0}

    def _link_exists(source_id: str, target_id: str) -> bool:
        return bind.execute(sa.text(
            "SELECT 1 FROM work_item_links "
            "WHERE source_id = :s AND target_id = :t AND link_type = 'relates_to'"
        ), {"s": source_id, "t": target_id}).first() is not None

    def _add_link(source_id: str, target_id: str, ts: str) -> None:
        if target_id == source_id or _link_exists(source_id, target_id):
            return
        bind.execute(sa.text(
            "INSERT INTO work_item_links (id, source_id, target_id, link_type, "
            "created_at, updated_at) VALUES (:id, :s, :t, 'relates_to', :ts, :ts)"
        ), {"id": _new_id(bind), "s": source_id, "t": target_id, "ts": ts})
        report["links"] += 1

    def _label_ids(project_id, names: list[str]) -> list[str]:
        ids: list[str] = []
        for name in names:
            name_lower = name.lower()
            existing = bind.execute(sa.text(
                "SELECT id FROM labels WHERE project_id = :p AND name_lower = :n"
            ), {"p": project_id, "n": name_lower}).scalar()
            if existing is None:
                existing = _new_id(bind)
                bind.execute(sa.text(
                    "INSERT INTO labels (id, project_id, name, name_lower, "
                    "created_at, updated_at) VALUES (:id, :p, :n, :n, :ts, :ts)"
                ), {"id": existing, "p": project_id, "n": name, "ts": ts_now})
                report["labels"] += 1
            ids.append(existing)
        return ids

    for issue in rows:
        issue_id = issue["id"]
        if issue_id in mapped_by_legacy:
            report["already_mapped"] += 1
            continue

        project_id = issue["project_id"]
        ts_now = issue["updated_at"]
        wi_type = _ISSUE_TYPE_MAP.get(issue["issue_type"], "task")
        next_status, resolution = _ISSUE_STATUS_MAP.get(
            issue["status"], ("needs_triage", None)
        )
        label_names = _parse_labels(issue["labels"])
        if issue["issue_type"] == "incident" and "incident" not in label_names:
            label_names.append("incident")

        number = counters.get(project_id, 1)
        counters[project_id] = number + 1
        new_rank = increment(max_ranks.get(project_id) or "")
        max_ranks[project_id] = new_rank

        work_item_id = _new_id(bind)
        bind.execute(sa.text(
            """
            INSERT INTO work_items
                (id, project_id, number, rank, title, description, type,
                 status, revision, priority, owner_id, reporter_id,
                 acceptance_criteria, resolution, severity, environment,
                 reproduction_steps, story_points, due_date,
                 completion_percentage, source_summary, created_at, updated_at)
            VALUES
                (:id, :project_id, :number, :rank, :title, :description,
                 :type, :status, 1, :priority, :owner_id, :reporter_id,
                 :acceptance_criteria, :resolution, :severity, :environment,
                 :reproduction_steps, :story_points, :due_date, 0,
                 'issue_merge', :created_at, :updated_at)
            """
        ), {
            "id": work_item_id,
            "project_id": project_id,
            "number": number,
            "rank": new_rank,
            "title": issue["summary"],
            "description": issue["description"],
            "type": wi_type,
            "status": next_status,
            "priority": issue["priority"],
            "owner_id": issue["assignee_id"],
            "reporter_id": issue["reporter_id"],
            "acceptance_criteria": issue["acceptance_criteria"],
            "resolution": resolution,
            "severity": issue["severity"],
            "environment": issue["environment"],
            "reproduction_steps": issue["reproduction_steps"],
            "story_points": issue["story_points"],
            "due_date": issue["due_date"],
            "created_at": issue["created_at"],
            "updated_at": issue["updated_at"],
        })
        report["created"] += 1
        mapped_by_legacy[issue_id] = work_item_id

        bind.execute(sa.text(
            "INSERT INTO legacy_id_map (id, entity_type, legacy_id, work_item_id) "
            "VALUES (:id, 'issue', :legacy_id, :work_item_id)"
        ), {"id": _new_id(bind), "legacy_id": issue_id, "work_item_id": work_item_id})

        # Historical issue key keeps resolving via by-key.
        alias = bind.execute(sa.text(
            "SELECT work_item_id FROM work_item_key_aliases WHERE key = :k"
        ), {"k": issue["issue_key"]}).scalar()
        if alias is None:
            bind.execute(sa.text(
                "INSERT INTO work_item_key_aliases (id, key, work_item_id, "
                "created_at, updated_at) VALUES (:id, :k, :w, :ts, :ts)"
            ), {"id": _new_id(bind), "k": issue["issue_key"],
                "w": work_item_id, "ts": ts_now})

        # Labels: reuse the project label rows (JR-M03 shape).
        for label_id in _label_ids(project_id, label_names):
            bind.execute(sa.text(
                "INSERT INTO work_item_labels (work_item_id, label_id) "
                "VALUES (:w, :l)"
            ), {"w": work_item_id, "l": label_id})

        # Associations -> relates_to links.
        if issue["related_work_item_id"] is not None:
            _add_link(work_item_id, issue["related_work_item_id"], ts_now)
        if issue["requirement_id"] is not None:
            requirement_wi = requirement_map.get(issue["requirement_id"])
            if requirement_wi is not None:
                _add_link(work_item_id, requirement_wi, ts_now)

        # release_id -> release_items row.
        if issue["release_id"] is not None:
            bind.execute(sa.text(
                "INSERT INTO release_items (id, release_id, work_item_id, title, "
                "status, owner_id, created_at, updated_at) "
                "VALUES (:id, :r, :w, :title, 'planned', :owner, :ts, :ts)"
            ), {"id": _new_id(bind), "r": issue["release_id"],
                "w": work_item_id, "title": issue["summary"],
                "owner": issue["assignee_id"], "ts": ts_now})

        # sprint_id -> sprint_items row (JR-M09 will drop these columns).
        if issue["sprint_id"] is not None:
            bind.execute(sa.text(
                "INSERT INTO sprint_items (id, sprint_id, work_item_id, item_type, "
                "title, description, status, assignee_id, story_points, "
                "created_at, updated_at) VALUES (:id, :s, :w, :it, :title, "
                ":description, :st, :assignee, :sp, :ts, :ts)"
            ), {"id": _new_id(bind), "s": issue["sprint_id"], "w": work_item_id,
                "it": "bug" if wi_type == "bug" else "task",
                "title": issue["summary"], "description": issue["description"],
                "st": _SPRINT_ITEM_STATUS_MAP.get(issue["status"], "todo"),
                "assignee": issue["assignee_id"], "sp": issue["story_points"],
                "ts": ts_now})

        # test_case_id -> write the defect link back onto the test case.
        if issue["test_case_id"] is not None:
            bind.execute(sa.text(
                "UPDATE test_cases SET work_item_id = :w WHERE id = :tc"
            ), {"w": work_item_id, "tc": issue["test_case_id"]})

        # ai_triage -> system comment, annotated with its origin.
        if issue["ai_triage"]:
            bind.execute(sa.text(
                "INSERT INTO comments (id, entity_type, entity_id, author_id, "
                "content, created_at, updated_at) "
                "VALUES (:id, 'work_item', :e, :author, :content, :ts, :ts)"
            ), {"id": _new_id(bind), "e": work_item_id,
                "author": issue["reporter_id"],
                "content": f"{issue['ai_triage']}\n\n（迁移自原 AI 分诊）",
                "ts": ts_now})

    # Persist per-project number counters.
    for pid, next_number in counters.items():
        bind.execute(sa.text(
            "UPDATE projects SET next_work_item_number = :n WHERE id = :pid"
        ), {"n": next_number, "pid": pid})

    print(
        f"[issue-merge] created={report['created']} "
        f"already_mapped={report['already_mapped']} links={report['links']} "
        f"labels_created={report['labels']}"
    )


def _unmerge_issues(bind) -> None:
    """Rollback helper: remove work items (and their satellites) that this
    migration created, per legacy_id_map. The issues table stays intact."""

    mapped = [
        row["work_item_id"]
        for row in bind.execute(sa.text(
            "SELECT work_item_id FROM legacy_id_map WHERE entity_type = 'issue'"
        )).mappings()
    ]
    if not mapped:
        return

    def _in_clause(prefix: str) -> str:
        return ", ".join(f":{prefix}{i}" for i in range(len(mapped)))

    params = {f"w{i}": wid for i, wid in enumerate(mapped)}
    in_ids = _in_clause("w")

    bind.execute(sa.text(
        f"DELETE FROM comments WHERE entity_type = 'work_item' "
        f"AND entity_id IN ({in_ids})"
    ), params)
    bind.execute(sa.text(
        f"DELETE FROM work_item_links WHERE source_id IN ({in_ids}) "
        f"OR target_id IN ({in_ids})"
    ), params)
    bind.execute(sa.text(
        f"DELETE FROM release_items WHERE work_item_id IN ({in_ids})"
    ), params)
    bind.execute(sa.text(
        f"DELETE FROM sprint_items WHERE work_item_id IN ({in_ids})"
    ), params)
    bind.execute(sa.text(
        f"UPDATE test_cases SET work_item_id = NULL WHERE work_item_id IN ({in_ids})"
    ), params)
    bind.execute(sa.text(
        f"DELETE FROM work_item_labels WHERE work_item_id IN ({in_ids})"
    ), params)
    bind.execute(sa.text(
        f"DELETE FROM work_item_key_aliases WHERE work_item_id IN ({in_ids})"
    ), params)
    bind.execute(sa.text(
        "DELETE FROM legacy_id_map WHERE entity_type = 'issue'"
    ))
    bind.execute(sa.text(
        f"DELETE FROM work_items WHERE id IN ({in_ids})"
    ), params)


def upgrade() -> None:
    bind = op.get_bind()

    op.add_column("work_items", sa.Column("severity", sa.String(50), nullable=True))
    op.add_column("work_items", sa.Column("environment", sa.Text(), nullable=True))
    op.add_column("work_items", sa.Column("reproduction_steps", sa.Text(), nullable=True))

    _migrate_issues(bind)


def downgrade() -> None:
    bind = op.get_bind()
    _unmerge_issues(bind)

    # No indexes/defaults on these columns, so the batch recreate is a plain
    # table copy on both SQLite and PostgreSQL.
    with op.batch_alter_table("work_items") as batch:
        batch.drop_column("reproduction_steps")
        batch.drop_column("environment")
        batch.drop_column("severity")
