"""The JR-PM04 migration preserves legacy Gantt rows and projects supported data."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20261001_0026"
REVISION = "20261001_0027"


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


def _seed_legacy_gantt(db_path: Path) -> dict[str, str]:
    prepared = _alembic(db_path, "upgrade", PARENT_REVISION)
    assert prepared.returncode == 0, prepared.stderr or prepared.stdout

    ids = {
        "owner": uuid.uuid4().hex,
        "project": uuid.uuid4().hex,
        "existing_item": uuid.uuid4().hex,
        "blocker": uuid.uuid4().hex,
        "dependent": uuid.uuid4().hex,
        "milestone": uuid.uuid4().hex,
        "summary": uuid.uuid4().hex,
        "invalid_dates": uuid.uuid4().hex,
        "fs_dependency": uuid.uuid4().hex,
        "ss_dependency": uuid.uuid4().hex,
    }
    timestamp = "2026-09-01 00:00:00"
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO users (id, username, email, is_active, role, user_kind, "
            "created_at, updated_at) VALUES (?, 'gantt-migrator', 'gantt-migrator@example.test', "
            "1, 'owner', 'human', ?, ?)",
            (ids["owner"], timestamp, timestamp),
        )
        db.execute(
            "INSERT INTO projects (id, name, key, status, owner_id, next_work_item_number, "
            "created_at, updated_at) VALUES (?, 'Gantt migration', 'GTMIG', 'active', ?, 1, ?, ?)",
            (ids["project"], ids["owner"], timestamp, timestamp),
        )
        # Simulate a stale allocator and a historical key alias that collides
        # with the otherwise-next generated key.
        db.execute(
            "INSERT INTO work_items (id, project_id, number, title, type, status, priority, "
            "revision, created_at, updated_at) VALUES (?, ?, 1, '已有事项', 'task', "
            "'needs_triage', 'medium', 1, ?, ?)",
            (ids["existing_item"], ids["project"], timestamp, timestamp),
        )
        db.execute(
            "INSERT INTO work_item_key_aliases (id, key, work_item_id, created_at, updated_at) "
            "VALUES (?, 'GTMIG-2', ?, ?, ?)",
            (uuid.uuid4().hex, ids["existing_item"], timestamp, timestamp),
        )

        task_rows = [
            (ids["blocker"], "前置交付", "task", "in_progress", "2026-10-01", "2026-10-05", 0.4),
            (ids["dependent"], "完成后置交付", "task", "completed", "2026-10-06", "2026-10-09", 1.0),
            (ids["milestone"], "正式发布", "milestone", "completed", None, "2026-10-10", 1.0),
            (ids["summary"], "旧汇总节点", "summary", "not_started", None, None, 0.0),
            (ids["invalid_dates"], "日期冲突事项", "task", "legacy_unknown", "2026-10-20", "2026-10-10", 0.2),
        ]
        for task_id, title, task_type, status, start, end, progress in task_rows:
            db.execute(
                "INSERT INTO gantt_tasks (id, project_id, title, task_type, status, assignee_id, "
                "start_date, end_date, progress, sort_order, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
                (
                    task_id, ids["project"], title, task_type, status, ids["owner"],
                    start, end, progress, timestamp, timestamp,
                ),
            )
        # Preserve a legacy hierarchy link without forcing it into a WorkItem hierarchy.
        db.execute(
            "UPDATE gantt_tasks SET parent_id = ? WHERE id = ?",
            (ids["summary"], ids["blocker"]),
        )
        db.execute(
            "INSERT INTO gantt_dependencies (id, predecessor_id, successor_id, dep_type, lag_days, "
            "created_at, updated_at) VALUES (?, ?, ?, 'finish_to_start', 0, ?, ?)",
            (ids["fs_dependency"], ids["blocker"], ids["dependent"], timestamp, timestamp),
        )
        db.execute(
            "INSERT INTO gantt_dependencies (id, predecessor_id, successor_id, dep_type, lag_days, "
            "created_at, updated_at) VALUES (?, ?, ?, 'start_to_start', 0, ?, ?)",
            (ids["ss_dependency"], ids["dependent"], ids["blocker"], timestamp, timestamp),
        )
        db.commit()
    return ids


def test_gantt_rows_map_to_canonical_records_and_unsupported_rows_stay_readable(
    tmp_path: Path,
):
    db_path = tmp_path / "gantt-migration.db"
    ids = _seed_legacy_gantt(db_path)

    upgraded = _alembic(db_path, "upgrade", REVISION)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    assert "projected=1 compatibility_only=1" in upgraded.stdout

    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        work_items = {
            row["id"]: row
            for row in db.execute(
                "SELECT id, project_id, number, title, status, owner_id, start_date, due_date, "
                "completion_percentage FROM work_items"
            )
        }
        assert ids["blocker"] in work_items
        assert sorted(
            work_items[item_id]["number"]
            for item_id in (ids["blocker"], ids["dependent"], ids["summary"], ids["invalid_dates"])
        ) == [3, 4, 5, 6]
        assert work_items[ids["blocker"]]["title"] == "前置交付"
        assert work_items[ids["blocker"]]["status"] == "in_progress"
        assert work_items[ids["blocker"]]["owner_id"] == ids["owner"]
        assert work_items[ids["blocker"]]["start_date"] == "2026-10-01"
        assert work_items[ids["dependent"]]["status"] == "done"
        assert work_items[ids["dependent"]]["completion_percentage"] == 100
        assert work_items[ids["invalid_dates"]]["status"] == "needs_triage"
        assert work_items[ids["invalid_dates"]]["start_date"] is None
        assert work_items[ids["invalid_dates"]]["due_date"] is None

        milestone = db.execute(
            "SELECT id, project_id, name, status, due_date FROM milestones WHERE id = ?",
            (ids["milestone"],),
        ).fetchone()
        assert milestone["project_id"] == ids["project"]
        assert milestone["name"] == "正式发布"
        assert milestone["status"] == "completed"
        assert milestone["due_date"].startswith("2026-10-10")

        task_mappings = {
            row["legacy_task_id"]: row
            for row in db.execute(
                "SELECT legacy_task_id, target_entity_type, target_entity_id, mapping_status, notes "
                "FROM gantt_task_mappings"
            )
        }
        assert task_mappings[ids["blocker"]]["target_entity_id"] == ids["blocker"]
        assert task_mappings[ids["milestone"]]["target_entity_type"] == "milestone"
        assert task_mappings[ids["summary"]]["mapping_status"] == "mapped_with_notes"
        assert "层级" in task_mappings[ids["summary"]]["notes"]
        assert "晚于截止日期" in task_mappings[ids["invalid_dates"]]["notes"]
        assert "未知旧状态" in task_mappings[ids["invalid_dates"]]["notes"]

        link = db.execute(
            "SELECT id, source_id, target_id, link_type FROM work_item_links "
            "WHERE id = ?", (ids["fs_dependency"],),
        ).fetchone()
        assert tuple(link) == (
            ids["fs_dependency"], ids["blocker"], ids["dependent"], "blocks"
        )
        dependency_mappings = {
            row["legacy_dependency_id"]: row
            for row in db.execute(
                "SELECT legacy_dependency_id, work_item_link_id, mapping_status "
                "FROM gantt_dependency_mappings"
            )
        }
        assert dependency_mappings[ids["fs_dependency"]]["mapping_status"] == "projected"
        assert dependency_mappings[ids["fs_dependency"]]["work_item_link_id"] == ids["fs_dependency"]
        assert dependency_mappings[ids["ss_dependency"]]["mapping_status"] == "compatibility_only"

        # The original records and their IDs remain available for compatibility reads.
        assert db.execute(
            "SELECT COUNT(*) FROM gantt_tasks"
        ).fetchone()[0] == 5
        assert db.execute(
            "SELECT COUNT(*) FROM gantt_dependencies"
        ).fetchone()[0] == 2
        assert db.execute(
            "SELECT parent_id FROM gantt_tasks WHERE id = ?", (ids["blocker"],)
        ).fetchone()[0] == ids["summary"]
        assert db.execute(
            "SELECT next_work_item_number FROM projects WHERE id = ?", (ids["project"],)
        ).fetchone()[0] == 7

    refused_downgrade = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert refused_downgrade.returncode != 0
    assert "Cannot drop legacy Gantt mappings" in refused_downgrade.stderr
