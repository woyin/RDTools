"""JR-M06 migration test: the issues table drop (20260928_0017).

Covers the safety contract of the irreversible final step of the issue
merge:

- upgrade refuses to run while any ``issues`` row lacks a
  ``legacy_id_map(entity_type='issue')`` record (hard RuntimeError, no
  data loss);
- once fully mapped, upgrade backfills ``work_items.source_key`` from
  ``issues.source_key`` through the legacy map, applies the
  ``uq_work_items_source_key`` unique constraint and drops ``issues``;
- downgrade recreates an empty ``issues`` table (original structure) and
  drops ``work_items.source_key`` again; the merged work items and their
  dedup rows survive in both directions (data recovery of the dropped
  issues rows is out of scope — rows live on as work items).

Executed through the real alembic chain (PARENT_REVISION = 20260928_0016).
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

PARENT_REVISION = "20260928_0016"
REVISION = "20260928_0017"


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
    two issues: one fully mapped in legacy_id_map, one not (yet)."""

    prepared = _alembic(db_path, "upgrade", PARENT_REVISION)
    assert prepared.returncode == 0, prepared.stderr or prepared.stdout

    ids = {
        "owner": uuid.uuid4().hex,
        "project": uuid.uuid4().hex,
        "merged": uuid.uuid4().hex,
        "orphan_item": uuid.uuid4().hex,
        "i_mapped": uuid.uuid4().hex,
        "i_unmapped": uuid.uuid4().hex,
    }
    ts = "2026-09-01 00:00:00"
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO users (id, username, email, is_active, role, created_at, updated_at) "
            "VALUES (?, '迁移员', 'issue-drop-migrator@example.com', 1, 'owner', ?, ?)",
            (ids["owner"], ts, ts),
        )
        db.execute(
            "INSERT INTO projects (id, name, key, status, owner_id, next_work_item_number, "
            "created_at, updated_at) VALUES (?, '退役迁移项目', 'IDRP', 'active', ?, 1, ?, ?)",
            (ids["project"], ids["owner"], ts, ts),
        )
        # The bug work item the mapped issue was merged into by JR-M05.
        db.execute(
            "INSERT INTO work_items (id, project_id, number, title, type, status, priority, "
            "revision, reporter_id, created_at, updated_at) "
            "VALUES (?, ?, 1, '已合并缺陷', 'bug', 'needs_triage', 'high', 1, ?, ?, ?)",
            (ids["merged"], ids["project"], ids["owner"], ts, ts),
        )
        # A second work item the (still unmapped) issue will map to later.
        db.execute(
            "INSERT INTO work_items (id, project_id, number, title, type, status, priority, "
            "revision, reporter_id, created_at, updated_at) "
            "VALUES (?, ?, 2, '待映射缺陷', 'bug', 'needs_triage', 'high', 1, ?, ?, ?)",
            (ids["orphan_item"], ids["project"], ids["owner"], ts, ts),
        )
        for iid, key in ((ids["i_mapped"], "IDRP-1001"), (ids["i_unmapped"], "IDRP-1002")):
            db.execute(
                "INSERT INTO issues (id, project_id, issue_key, issue_type, summary, "
                "description, status, priority, severity, source_key, assignee_id, "
                "reporter_id, created_at, updated_at) "
                "VALUES (?, ?, ?, 'bug', ?, ?, 'open', 'high', 'major', ?, ?, ?, ?, ?)",
                (iid, ids["project"], key, f"问题摘要 {key}", f"问题描述 {key}",
                 f"src-{key.lower()}", ids["owner"], ids["owner"], ts, ts),
            )
        # Only the first issue is mapped so far.
        db.execute(
            "INSERT INTO legacy_id_map (id, entity_type, legacy_id, work_item_id, "
            "created_at, updated_at) VALUES (?, 'issue', ?, ?, ?, ?)",
            (uuid.uuid4().hex, ids["i_mapped"], ids["merged"], ts, ts),
        )
        db.commit()
    return ids


def test_issue_table_drop_requires_full_legacy_mapping(tmp_path):
    db_path = tmp_path / "migr.db"
    ids = _seed_parent_state(db_path)

    # --- upgrade refuses while one issue is unmapped ---
    refused = _alembic(db_path, "upgrade", "head")
    assert refused.returncode != 0
    assert "no legacy_id_map" in (refused.stderr + refused.stdout)
    with sqlite3.connect(db_path) as db:
        # Nothing was dropped or half-applied.
        tables = {
            r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "issues" in tables
        columns = {r[1] for r in db.execute("PRAGMA table_info(work_items)")}
        assert "source_key" not in columns

    # --- completing the map lets the upgrade through ---
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO legacy_id_map (id, entity_type, legacy_id, work_item_id, "
            "created_at, updated_at) VALUES (?, 'issue', ?, ?, '2026-09-01 00:00:00', "
            "'2026-09-01 00:00:00')",
            (uuid.uuid4().hex, ids["i_unmapped"], ids["orphan_item"]),
        )
        db.commit()

    upgraded = _alembic(db_path, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    with sqlite3.connect(db_path) as db:
        tables = {
            r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "issues" not in tables
        # source_key backfilled from issues through the legacy map.
        assert db.execute(
            "SELECT source_key FROM work_items WHERE id = ?", (ids["merged"],)
        ).fetchone()[0] == "src-idrp-1001"
        assert db.execute(
            "SELECT source_key FROM work_items WHERE id = ?", (ids["orphan_item"],)
        ).fetchone()[0] == "src-idrp-1002"
        # SQLite renames unique constraints to sqlite_autoindex_*; assert the
        # uniqueness behavior instead of the alembic-side constraint name.
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "UPDATE work_items SET source_key = 'src-idrp-1001' WHERE id <> ?",
                (ids["merged"],),
            )

    # --- downgrade recreates the empty issues shell, drops source_key ---
    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        tables = {
            r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "issues" in tables
        assert db.execute("SELECT COUNT(*) FROM issues").fetchone()[0] == 0
        columns = {r[1] for r in db.execute("PRAGMA table_info(issues)")}
        assert {
            "id", "project_id", "issue_key", "issue_type", "summary", "status",
            "priority", "severity", "reporter_id", "related_work_item_id", "source_key",
        } <= columns
        wi_columns = {r[1] for r in db.execute("PRAGMA table_info(work_items)")}
        assert "source_key" not in wi_columns
        # The merged work items survive the rollback.
        assert db.execute("SELECT COUNT(*) FROM work_items").fetchone()[0] == 2

    # --- and the chain round-trips back to head ---
    again = _alembic(db_path, "upgrade", "head")
    assert again.returncode == 0, again.stderr or again.stdout
