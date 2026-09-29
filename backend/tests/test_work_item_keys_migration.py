"""The work-item-keys migration backfills project-scoped numbers (JR-M01).

Existing rows get 1..n per project ordered by ``created_at, id``; the
project counter is set past the highest allocated number so the next
created item does not collide. A database at the parent revision already
contains real ``projects``/``work_items`` tables, so only the migration
chain can represent the backfill faithfully.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0008"
REVISION = "20260928_0009"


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


def _seed_parent_state(db_path: Path) -> tuple[str, list[str]]:
    prepared = _alembic(db_path, "upgrade", PARENT_REVISION)
    assert prepared.returncode == 0, prepared.stderr or prepared.stdout

    user_id = uuid.uuid4().hex
    project_id = uuid.uuid4().hex
    other_project_id = uuid.uuid4().hex
    base = datetime(2026, 1, 1, 12, 0, 0)
    item_ids: list[str] = []
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO users (id, username, email, is_active, role) "
            "VALUES (?, ?, ?, 1, 'member')",
            (user_id, f"u-{user_id[:8]}", f"{user_id[:8]}@example.test"),
        )
        for pid, key in ((project_id, "BACKF"), (other_project_id, "OTHER")):
            db.execute(
                "INSERT INTO projects (id, name, key, status, owner_id, created_at, updated_at) "
                "VALUES (?, ?, ?, 'active', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (pid, f"Project {key}", key, user_id),
            )
        # Insert deliberately out of created_at order: BACKF-3 is oldest,
        # then BACKF-1, then BACKF-2 (same timestamp, id decides), plus one
        # item without a project that must stay untouched, and one item in
        # the other project.
        rows = [
            ("b3", project_id, base, "oldest"),
            ("b1", project_id, base + timedelta(days=1), "a"),
            ("b2", project_id, base + timedelta(days=1), "b"),
            ("orphan", None, base, "no project"),
            ("o1", other_project_id, base, "other"),
        ]
        for suffix, pid, created_at, title in rows:
            item_id = uuid.uuid4().hex
            item_ids.append(item_id)
            db.execute(
                "INSERT INTO work_items (id, title, type, status, priority, "
                "project_id, reporter_id, created_at, updated_at) "
                "VALUES (?, ?, 'task', 'needs_triage', 'medium', ?, ?, ?, ?)",
                (
                    item_id,
                    f"{suffix}-{title}",
                    pid,
                    user_id,
                    created_at.isoformat(" "),
                    created_at.isoformat(" "),
                ),
            )
            if suffix == "b2":
                b2_id = item_id
        db.commit()
    return project_id, [item_ids[0], item_ids[1], b2_id, item_ids[3], item_ids[4]]


def test_backfill_orders_existing_items_per_project_and_advances_the_counter(
    tmp_path: Path,
):
    db_path = tmp_path / "work-item-keys.db"
    project_id, (b3_id, b1_id, b2_id, orphan_id, other_id) = _seed_parent_state(db_path)

    upgraded = _alembic(db_path, "upgrade", REVISION)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    with sqlite3.connect(db_path) as db:
        numbers = dict(db.execute("SELECT id, number FROM work_items").fetchall())
        # Oldest first (created_at, id): b3 -> 1; b1 and b2 share a created_at
        # so the id breaks the tie (random hex — either order is valid).
        assert numbers[b3_id] == 1
        assert {numbers[b1_id], numbers[b2_id]} == {2, 3}
        # Items without a project and items of other projects do not take
        # numbers from this project's sequence.
        assert numbers[orphan_id] is None
        assert numbers[other_id] == 1
        next_number = db.execute(
            "SELECT next_work_item_number FROM projects WHERE id = ?", (project_id,)
        ).fetchone()[0]
        assert next_number == 4
        # SQLite surfaces the unique constraint through its auto-index;
        # verify uniqueness directly instead.
        assert db.execute(
            "SELECT count(*) FROM (SELECT project_id, number FROM work_items "
            "WHERE project_id IS NOT NULL AND number IS NOT NULL "
            "GROUP BY project_id, number HAVING count(*) > 1)"
        ).fetchone()[0] == 0
        alias_columns = {
            row[1] for row in db.execute("PRAGMA table_info(work_item_key_aliases)")
        }
        assert {"id", "key", "work_item_id"} <= alias_columns

    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        work_item_columns = {
            row[1] for row in db.execute("PRAGMA table_info(work_items)")
        }
        assert "number" not in work_item_columns
        project_columns = {
            row[1] for row in db.execute("PRAGMA table_info(projects)")
        }
        assert "next_work_item_number" not in project_columns
        tables = {
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert "work_item_key_aliases" not in tables
