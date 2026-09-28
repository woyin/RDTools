"""The system-job lineage migration can upgrade and downgrade its parent schema."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0001"
REVISION = "20260928_0002"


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


def _seed_parent_schema(db_path: Path) -> None:
    # Build the parent schema through the real migration chain. A real
    # database at PARENT_REVISION already contains the tables later
    # migrations batch-alter (delivery_webhook_events, delivery_artifacts,
    # issues, ai_usage_records, ...), so only the chain itself can represent
    # that state faithfully.
    prepared = _alembic(db_path, "upgrade", PARENT_REVISION)
    assert prepared.returncode == 0, prepared.stderr or prepared.stdout
    user_id = uuid.uuid4().hex
    project_id = uuid.uuid4().hex
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO users (id, username, email, is_active, role) "
            "VALUES (?, ?, ?, 1, 'member')",
            (user_id, "job-lineage-seed", "job-lineage-seed@example.invalid"),
        )
        db.execute(
            "INSERT INTO projects (id, name, key, status, owner_id) "
            "VALUES (?, 'Job Lineage Seed', 'JOBLINEAGE', 'active', ?)",
            (project_id, user_id),
        )


def test_system_job_lineage_migration_round_trips(tmp_path: Path):
    db_path = tmp_path / "scheduled-job-lineage.db"
    _seed_parent_schema(db_path)

    upgraded = _alembic(db_path, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    with sqlite3.connect(db_path) as db:
        check_sql = db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'execution_jobs'"
        ).fetchone()[0]
        assert "lineage_status = 'system'" in check_sql
        project_id = db.execute("SELECT id FROM projects WHERE key = 'JOBLINEAGE'").fetchone()[0]
        db.execute(
            """INSERT INTO execution_jobs
               (id, project_id, action, payload, lineage_status, status,
                cancel_requested, attempt_count)
               VALUES ('job-1', ?, 'scheduled_task', '{}',
                       'system', 'pending', 0, 0)""",
            (project_id,),
        )
        db.commit()

    with sqlite3.connect(db_path) as db:
        db.execute("DELETE FROM execution_jobs WHERE id = 'job-1'")
        db.commit()
    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        old_check_sql = db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'execution_jobs'"
        ).fetchone()[0]
        assert "lineage_status = 'system'" not in old_check_sql

    restored = _alembic(db_path, "upgrade", REVISION)
    assert restored.returncode == 0, restored.stderr or restored.stdout
