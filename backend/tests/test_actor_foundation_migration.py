"""Integration tests for the actor foundation schema migration."""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]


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


def _columns(db_path: Path, table: str) -> set[str]:
    with sqlite3.connect(db_path) as connection:
        return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def test_upgrade_head_creates_actor_foundation_schema(tmp_path: Path):
    db_path = tmp_path / "rdtools.db"
    run = _alembic(db_path, "upgrade", "head")
    assert run.returncode == 0, run.stderr

    assert {"user_kind", "agent_name"} <= _columns(db_path, "users")
    assert "work_item_id" in _columns(db_path, "coding_agent_runs")
    assert "actor_type" in _columns(db_path, "kanban_card_moves")
    assert "actor_type" in _columns(db_path, "audit_logs")
    assert {
        "id", "subject_type", "subject_id", "decision", "user_id", "note", "decided_at",
    } <= _columns(db_path, "ai_decision_events")


def test_upgrade_head_is_alembic_check_clean(tmp_path: Path):
    db_path = tmp_path / "rdtools.db"
    assert _alembic(db_path, "upgrade", "head").returncode == 0
    check = _alembic(db_path, "check")
    assert check.returncode == 0, check.stdout + check.stderr
