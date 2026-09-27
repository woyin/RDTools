"""The system-job lineage migration can upgrade and downgrade its parent schema."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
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


def _stamp_parent_schema(db_path: Path) -> None:
    with sqlite3.connect(db_path) as db:
        db.executescript(
            """
            CREATE TABLE projects (id CHAR(32) PRIMARY KEY);
            CREATE TABLE agent_runs (
                id CHAR(32) PRIMARY KEY,
                project_id CHAR(32) NOT NULL,
                UNIQUE (id, project_id)
            );
            CREATE TABLE coding_agent_runs (
                id CHAR(32) PRIMARY KEY,
                project_id CHAR(32) NOT NULL,
                UNIQUE (id, project_id)
            );
            CREATE TABLE execution_jobs (
                id CHAR(32) PRIMARY KEY,
                project_id CHAR(32) NOT NULL,
                action VARCHAR(50) NOT NULL,
                idempotency_key VARCHAR(100),
                payload JSON NOT NULL,
                agent_run_id CHAR(32),
                coding_run_id CHAR(32),
                lineage_status VARCHAR(30) NOT NULL DEFAULT 'legacy_unresolved',
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                available_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                lease_owner VARCHAR(120),
                lease_token CHAR(32),
                lease_expires_at DATETIME,
                cancel_requested BOOLEAN NOT NULL DEFAULT 0,
                finished_cancel DATETIME,
                error_code VARCHAR(50),
                error_detail TEXT,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT uq_execution_job_intent UNIQUE (action, idempotency_key),
                CONSTRAINT uq_execution_job_id_project UNIQUE (id, project_id),
                CONSTRAINT ck_job_one_run_type
                    CHECK (agent_run_id IS NULL OR coding_run_id IS NULL),
                CONSTRAINT ck_job_lineage_status CHECK (
                    (lineage_status = 'bound' AND
                     (agent_run_id IS NOT NULL OR coding_run_id IS NOT NULL)) OR
                    (lineage_status = 'legacy_unresolved' AND
                     agent_run_id IS NULL AND coding_run_id IS NULL)
                ),
                CONSTRAINT ck_job_run_action CHECK (
                    (agent_run_id IS NULL OR action = 'agent_run') AND
                    (coding_run_id IS NULL OR action = 'coding_run')
                ),
                FOREIGN KEY (project_id) REFERENCES projects (id),
                FOREIGN KEY (agent_run_id, project_id)
                    REFERENCES agent_runs (id, project_id),
                FOREIGN KEY (coding_run_id, project_id)
                    REFERENCES coding_agent_runs (id, project_id)
            );
            CREATE INDEX ix_execution_jobs_status_available
                ON execution_jobs (status, available_at);
            CREATE TABLE alembic_version (
                version_num VARCHAR(32) NOT NULL PRIMARY KEY
            );
            """
        )
        db.execute(
            "INSERT INTO alembic_version (version_num) VALUES (?)",
            (PARENT_REVISION,),
        )


def test_system_job_lineage_migration_round_trips(tmp_path: Path):
    db_path = tmp_path / "scheduled-job-lineage.db"
    _stamp_parent_schema(db_path)

    upgraded = _alembic(db_path, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    with sqlite3.connect(db_path) as db:
        check_sql = db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'execution_jobs'"
        ).fetchone()[0]
        assert "lineage_status = 'system'" in check_sql
        db.execute("INSERT INTO projects (id) VALUES ('project-1')")
        db.execute(
            """INSERT INTO execution_jobs
               (id, project_id, action, payload, lineage_status, status,
                cancel_requested, attempt_count)
               VALUES ('job-1', 'project-1', 'scheduled_task', '{}',
                       'system', 'pending', 0, 0)"""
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
