"""The saved-filter RQL migration converts legacy conditions (JR-U06)."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0018"
REVISION = "20260928_0019"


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


def _seed_parent_schema(db_path: Path) -> tuple[str, str]:
    """Build the parent schema through the real chain and seed saved filters."""
    prepared = _alembic(db_path, "upgrade", PARENT_REVISION)
    assert prepared.returncode == 0, prepared.stderr or prepared.stdout

    user_id = uuid.uuid4().hex
    project_id = uuid.uuid4().hex
    migratable = json.dumps([
        {"field": "status", "operator": "eq", "value": "needs_triage"},
        {"field": "priority", "operator": "in", "value": ["high", "critical"]},
    ])
    with_project = json.dumps([
        {"field": "project_id", "operator": "eq", "value": project_id},
    ])
    with_assignee = json.dumps([
        {"field": "owner_id", "operator": "eq", "value": user_id},
    ])
    unmigratable = json.dumps([
        {"field": "tags", "operator": "contains", "value": "urgent"},
    ])
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO users (id, username, email, is_active, role) "
            "VALUES (?, ?, ?, 1, 'member')",
            (user_id, "filter-rql-seed", "filter-rql-seed@example.invalid"),
        )
        db.execute(
            "INSERT INTO projects (id, name, key, status, owner_id) "
            "VALUES (?, 'Filter RQL Seed', 'FILTERQ', 'active', ?)",
            (project_id, user_id),
        )
        for name, conditions, sort in (
            ("可迁移", migratable, json.dumps({"field": "created_at", "direction": "asc"})),
            ("带项目", with_project, None),
            ("带负责人", with_assignee, None),
            ("不可迁移", unmigratable, None),
        ):
            db.execute(
                "INSERT INTO saved_filters (id, name, owner_id, project_id, "
                "is_shared, conditions, sort, created_at, updated_at) "
                "VALUES (?, ?, ?, NULL, 0, ?, ?, datetime('now'), datetime('now'))",
                (uuid.uuid4().hex, name, user_id, conditions, sort),
            )
    return user_id, project_id


def test_saved_filter_rql_migration_round_trips(tmp_path: Path):
    db_path = tmp_path / "filter-rql.db"
    _user_id, _project_id = _seed_parent_schema(db_path)

    upgraded = _alembic(db_path, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    # Alembic's logger writes the migration report to stderr.
    report = upgraded.stdout + upgraded.stderr
    assert "[filters-rql-migration] converted=3" in report, report
    # The unmigratable filter is listed in the report, not silently dropped.
    assert "未迁移条件" in report, report

    with sqlite3.connect(db_path) as db:
        rows = {
            name: (rql, conditions, favorite)
            for name, rql, conditions, favorite in db.execute(
                "SELECT name, rql, conditions, favorite FROM saved_filters"
            ).fetchall()
        }
    assert rows["可迁移"][0] == (
        "status = 'needs_triage' AND priority IN ('high', 'critical') ORDER BY created ASC"
    )
    assert rows["带项目"][0] == "project = 'FILTERQ'"
    assert rows["带负责人"][0] == f"assignee = '{_user_id}'"
    assert rows["不可迁移"][0] is None
    assert all(rql is None for rql, _, _ in rows.values()) is False
    assert all(favorite == 0 for _, _, favorite in rows.values())
    # Legacy conditions column is preserved for rollback.
    assert json.loads(rows["可迁移"][1])[0]["field"] == "status"

    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {
            row[1] for row in db.execute("PRAGMA table_info(saved_filters)").fetchall()
        }
        remaining = db.execute(
            "SELECT name, conditions FROM saved_filters WHERE name = '可迁移'"
        ).fetchall()
    assert "rql" not in columns
    assert "favorite" not in columns
    assert remaining, "conditions column must survive the downgrade"

    again = _alembic(db_path, "upgrade", "head")
    assert again.returncode == 0, again.stderr or again.stdout
