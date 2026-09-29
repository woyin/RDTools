"""The hierarchy migration reports legacy violations without failing (JR-M02).

``work_items.type`` is VARCHAR, so the epic/story/subtask values need no
schema change; the upgrade instead scans existing rows and prints a
report. The downgrade folds the new types back to ``task`` — the rollback
step the task card requires.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0009"
REVISION = "20260928_0010"
REPORT_PREFIX = "[work-item-hierarchy]"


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


def _seed_legacy_rows(db_path: Path) -> dict[str, str]:
    """Seed pre-hierarchy rows, several of which violate the new rules."""

    prepared = _alembic(db_path, "upgrade", PARENT_REVISION)
    assert prepared.returncode == 0, prepared.stderr or prepared.stdout

    user_id = uuid.uuid4().hex
    project_id = uuid.uuid4().hex
    ids: dict[str, str] = {}
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO users (id, username, email, is_active, role) "
            "VALUES (?, ?, ?, 1, 'member')",
            (user_id, f"u-{user_id[:8]}", f"{user_id[:8]}@example.test"),
        )
        db.execute(
            "INSERT INTO projects (id, name, key, status, owner_id, created_at, updated_at) "
            "VALUES (?, 'Legacy', 'LEGHC', 'active', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (project_id, user_id),
        )

        def insert(tag: str, item_type: str, parent_tag: str | None) -> str:
            item_id = uuid.uuid4().hex
            ids[tag] = item_id
            parent_id = ids[parent_tag] if parent_tag else None
            db.execute(
                "INSERT INTO work_items (id, title, type, status, priority, "
                "project_id, parent_id, reporter_id, created_at, updated_at) "
                "VALUES (?, ?, ?, 'needs_triage', 'medium', ?, ?, ?, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (item_id, f"legacy-{tag}", item_type, project_id, parent_id, user_id),
            )
            return item_id

        # Compliant: a task root with a requirement under it.
        insert("epic_ok", "task", None)
        insert("story_ok", "requirement", "epic_ok")
        # Violations legacy writes could produce before the rules existed.
        insert("epic_nested", "epic", "epic_ok")
        insert("subtask_orphan", "subtask", None)
        insert("subtask_under_subtask", "subtask", "subtask_orphan")
        insert("bug_under_task", "bug", "subtask_orphan")
        # A legacy cycle: bug under task, task under bug.
        insert("cycle_a", "bug", None)
        insert("cycle_b", "task", "cycle_a")
        db.execute("UPDATE work_items SET parent_id = ? WHERE id = ?", (ids["cycle_b"], ids["cycle_a"]))
        db.commit()
    return ids


def test_upgrade_reports_violations_without_failing_and_downgrade_folds_back(
    tmp_path: Path,
):
    db_path = tmp_path / "work-item-hierarchy.db"
    ids = _seed_legacy_rows(db_path)

    upgraded = _alembic(db_path, "upgrade", REVISION)
    # The migration must NOT fail on the non-conforming legacy rows.
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    report = upgraded.stdout
    assert f"{REPORT_PREFIX} 存量不合规事项" in report
    for tag in ("epic_nested", "subtask_orphan", "subtask_under_subtask", "bug_under_task"):
        assert ids[tag] in report, f"{tag} missing from the report"
    assert "成环" in report
    assert f"{REPORT_PREFIX} 检查完成：共 8 条事项" in report

    with sqlite3.connect(db_path) as db:
        types = dict(db.execute("SELECT id, type FROM work_items").fetchall())
        assert types[ids["epic_ok"]] == "task"
        assert types[ids["epic_nested"]] == "epic"
        assert types[ids["subtask_orphan"]] == "subtask"

    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        types = dict(db.execute("SELECT id, type FROM work_items").fetchall())
        # Rollback step from the task card: the new types fold back to task.
        assert set(types.values()) <= {"task", "requirement", "bug", "change", "idea", "decision_follow_up", "technical_debt"}
        assert types[ids["epic_nested"]] == "task"
        assert types[ids["subtask_orphan"]] == "task"

    # The downgraded database can be upgraded again.
    again = _alembic(db_path, "upgrade", REVISION)
    assert again.returncode == 0, again.stderr or again.stdout
