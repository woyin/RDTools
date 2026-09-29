"""JR-M09 migration test: sprint items become pure membership (20260928_0018).

Covers the three conversion shapes required by the task card:

- linked entries keep their work_item_id untouched;
- unlinked entries are converted into real work items (title / description
  / story points / executor preserved, status mapped onto the work item
  vocabulary, todo→ready_for_planning, in_progress→in_progress,
  in_review→needs_validation, done→done);
- conflicts are resolved keep-latest: duplicate rows inside one sprint and
  the same work item claimed by two planning/active sprints both keep the
  newest row / newest sprint, the losers are removed (counted in the
  migration report).

Downgrade restores the legacy columns backfilled from the work items and
keeps the converted items alive.  Executed through the real alembic chain
(PARENT_REVISION = 20260928_0017).
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]

PARENT_REVISION = "20260928_0017"
REVISION = "20260928_0018"


def _alembic(db_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["RDTOOLS_DATABASE__URL"] = f"sqlite+aiosqlite:///{db_path}"
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _seed_parent_state(db_path: Path) -> dict[str, str]:
    """Build the parent schema through the real migration chain, then seed
    sprint items in all three conversion shapes."""

    prepared = _alembic(db_path, "upgrade", PARENT_REVISION)
    assert prepared.returncode == 0, prepared.stderr or prepared.stdout

    ids = {
        "owner": uuid.uuid4().hex,
        "project": uuid.uuid4().hex,
        "linked_wi": uuid.uuid4().hex,
        "sprint_old": uuid.uuid4().hex,
        "sprint_new": uuid.uuid4().hex,
        "item_linked": uuid.uuid4().hex,
        "item_orphan": uuid.uuid4().hex,
        "item_dup_keep": uuid.uuid4().hex,
        "item_dup_drop": uuid.uuid4().hex,
        "item_conflict_keep": uuid.uuid4().hex,
        "item_conflict_drop": uuid.uuid4().hex,
        "conflict_wi": uuid.uuid4().hex,
        "dup_wi": uuid.uuid4().hex,
    }
    early = "2026-09-01 00:00:00"
    late = "2026-09-10 00:00:00"
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO users (id, username, email, is_active, role, created_at, updated_at) "
            "VALUES (?, '迁移员', 'sprint-membership-migrator@example.com', 1, 'owner', ?, ?)",
            (ids["owner"], early, early),
        )
        db.execute(
            "INSERT INTO projects (id, name, key, status, owner_id, next_work_item_number, "
            "created_at, updated_at) VALUES (?, '迭代成员项目', 'SPM', 'active', ?, 4, ?, ?)",
            (ids["project"], ids["owner"], early, early),
        )
        # Work item already linked by a membership (keeps its id).
        db.execute(
            "INSERT INTO work_items (id, project_id, number, title, type, status, priority, "
            "revision, reporter_id, created_at, updated_at) "
            "VALUES (?, ?, 1, '已关联事项', 'task', 'in_progress', 'medium', 1, ?, ?, ?)",
            (ids["linked_wi"], ids["project"], ids["owner"], early, early),
        )
        # Work item claimed by two active sprints (conflict shape).
        db.execute(
            "INSERT INTO work_items (id, project_id, number, title, type, status, priority, "
            "revision, reporter_id, created_at, updated_at) "
            "VALUES (?, ?, 2, '冲突事项', 'task', 'in_progress', 'medium', 1, ?, ?, ?)",
            (ids["conflict_wi"], ids["project"], ids["owner"], early, early),
        )
        # Work item duplicated twice inside one sprint (duplicate shape).
        db.execute(
            "INSERT INTO work_items (id, project_id, number, title, type, status, priority, "
            "revision, reporter_id, created_at, updated_at) "
            "VALUES (?, ?, 3, '重复事项', 'task', 'in_progress', 'medium', 1, ?, ?, ?)",
            (ids["dup_wi"], ids["project"], ids["owner"], early, early),
        )
        for key, name, created in (
            ("sprint_old", "旧迭代", early),
            ("sprint_new", "新迭代", late),
        ):
            db.execute(
                "INSERT INTO sprints (id, project_id, name, status, goal, created_at, updated_at) "
                "VALUES (?, ?, ?, 'active', '目标', ?, ?)",
                (ids[key], ids["project"], name, created, created),
            )
        rows = [
            # (id, sprint, wi, title, item_type, status, story_points, created)
            ("item_linked", "sprint_old", "linked_wi", "已关联条目", "task", "todo", 5, early),
            ("item_orphan", "sprint_old", None, "独立条目", "task", "in_review", 3, early),
            ("item_dup_drop", "sprint_old", "dup_wi", "重复旧条目", "task", "todo", None, early),
            ("item_dup_keep", "sprint_old", "dup_wi", "重复新条目", "task", "todo", None, late),
            ("item_conflict_drop", "sprint_old", "conflict_wi", "旧迭代占位", "task", "todo", None, early),
            ("item_conflict_keep", "sprint_new", "conflict_wi", "新迭代占位", "task", "todo", None, late),
        ]
        for row_id, sprint_key, wi_key, title, item_type, status, points, created in rows:
            db.execute(
                "INSERT INTO sprint_items (id, sprint_id, work_item_id, item_type, title, "
                "description, status, story_points, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)",
                (
                    ids[row_id],
                    ids[sprint_key],
                    ids[wi_key] if wi_key else None,
                    item_type,
                    title,
                    status,
                    points,
                    created,
                    created,
                ),
            )
        db.commit()
    return ids


@pytest.mark.asyncio
async def test_sprint_membership_migration_round_trip(tmp_path):
    db_path = tmp_path / "m.db"
    ids = _seed_parent_state(db_path)

    upgraded = _alembic(db_path, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    assert "[sprint-item-membership]" in upgraded.stdout

    with sqlite3.connect(db_path) as db:
        columns = {
            row[1] for row in db.execute("PRAGMA table_info(sprint_items)").fetchall()
        }
        # Legacy payload columns are gone; membership columns remain.
        assert "title" not in columns
        assert "description" not in columns
        assert "status" not in columns
        assert "story_points" not in columns
        assert "item_type" not in columns
        assert {"id", "sprint_id", "work_item_id", "assignee_id", "reviewer_id"} <= columns

        # Linked entry keeps pointing at the same work item.
        linked = db.execute(
            "SELECT work_item_id FROM sprint_items WHERE id = ?", (ids["item_linked"],)
        ).fetchone()
        assert linked == (ids["linked_wi"],)

        # Unlinked entry was converted into a real work item.
        orphan = db.execute(
            "SELECT work_item_id FROM sprint_items WHERE id = ?", (ids["item_orphan"],)
        ).fetchone()
        assert orphan[0] is not None
        converted = db.execute(
            "SELECT title, description, type, status, story_points, source_summary "
            "FROM work_items WHERE id = ?",
            (orphan[0],),
        ).fetchone()
        assert converted == (
            "独立条目",
            None,
            "task",
            "needs_validation",  # in_review → needs_validation
            3.0,
            "sprint_item_migration",
        )

        # Duplicate rows inside one sprint: newest kept, older removed.
        dup_rows = db.execute(
            "SELECT id FROM sprint_items WHERE work_item_id = ? AND sprint_id = ?",
            (ids["dup_wi"], ids["sprint_old"]),
        ).fetchall()
        assert [r[0] for r in dup_rows] == [ids["item_dup_keep"]]

        # Same item in two active sprints: newest sprint kept.
        conflict_rows = db.execute(
            "SELECT id, sprint_id FROM sprint_items WHERE work_item_id = ?",
            (ids["conflict_wi"],),
        ).fetchall()
        assert conflict_rows == [(ids["item_conflict_keep"], ids["sprint_new"])]

        # The unique constraint is enforced: a second membership for the
        # same (sprint, work_item) pair must fail.
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO sprint_items (id, sprint_id, work_item_id, created_at, updated_at) "
                "VALUES (?, ?, ?, '2026-09-12 00:00:00', '2026-09-12 00:00:00')",
                (uuid.uuid4().hex, ids["sprint_old"], ids["linked_wi"]),
            )
            db.commit()
        db.rollback()

    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout

    with sqlite3.connect(db_path) as db:
        columns = {
            row[1] for row in db.execute("PRAGMA table_info(sprint_items)").fetchall()
        }
        assert {
            "title",
            "description",
            "status",
            "story_points",
            "item_type",
        } <= columns

        # Downgrade backfills legacy fields from the (kept) work item.
        orphan = db.execute(
            "SELECT work_item_id, title, status, story_points FROM sprint_items WHERE id = ?",
            (ids["item_orphan"],),
        ).fetchone()
        assert orphan[1:] == ("独立条目", "in_review", 3)  # reverse map of needs_validation

    again = _alembic(db_path, "upgrade", "head")
    assert again.returncode == 0, again.stderr or again.stdout
