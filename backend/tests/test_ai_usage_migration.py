"""AI usage migration preserves existing measurements and guards lossy downgrade."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0007"
REVISION = "20260928_0008"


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


@pytest.mark.ai_native_usage
def test_ai_usage_migration_adds_observation_state_and_keeps_existing_rows(
    tmp_path: Path,
):
    db_path = tmp_path / "ai-usage.db"
    with sqlite3.connect(db_path) as db:
        db.executescript(
            """
            CREATE TABLE ai_usage_records (
                id CHAR(32) PRIMARY KEY,
                call_id VARCHAR(255) NOT NULL UNIQUE,
                project_id CHAR(32) NOT NULL,
                user_id CHAR(32),
                task_type VARCHAR(50) NOT NULL,
                subject_id VARCHAR(255),
                run_id CHAR(32),
                job_id CHAR(32),
                attempt_id CHAR(32),
                work_item_id CHAR(32),
                draft_id CHAR(32),
                provider VARCHAR(50) NOT NULL,
                model VARCHAR(100) NOT NULL,
                prompt_version VARCHAR(50),
                prompt_tokens INTEGER NOT NULL DEFAULT 0,
                completion_tokens INTEGER NOT NULL DEFAULT 0,
                cached_tokens INTEGER NOT NULL DEFAULT 0,
                total_tokens INTEGER NOT NULL DEFAULT 0,
                latency_ms INTEGER,
                pricing_version VARCHAR(50) NOT NULL DEFAULT '2026-q1',
                cost_usd NUMERIC(12, 6),
                measurement_status VARCHAR(50) NOT NULL DEFAULT 'measured',
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            );
            CREATE TABLE alembic_version (
                version_num VARCHAR(32) NOT NULL PRIMARY KEY
            );
            INSERT INTO alembic_version(version_num) VALUES ('20260928_0007');
            INSERT INTO ai_usage_records(
                id, call_id, project_id, task_type, provider, model,
                prompt_tokens, completion_tokens, cached_tokens, total_tokens,
                created_at, updated_at
            ) VALUES (
                'old-id', 'old-call', 'old-project', 'agent', 'openai', 'gpt-4o-mini',
                10, 5, 0, 15, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
            );
            """
        )

    upgraded = _alembic(db_path, "upgrade", REVISION)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1]: row for row in db.execute("PRAGMA table_info(ai_usage_records)")}
        assert columns["project_id"][3] == 0
        assert columns["prompt_tokens"][3] == 0
        assert columns["completion_tokens"][3] == 0
        assert {
            "allocation_status",
            "outcome_status",
            "provider_request_id",
            "provider_details",
        } <= columns.keys()
        assert db.execute(
            "SELECT project_id, prompt_tokens, completion_tokens, allocation_status, outcome_status "
            "FROM ai_usage_records WHERE call_id='old-call'"
        ).fetchone() == ("old-project", 10, 5, "allocated", "success")
        db.execute(
            """INSERT INTO ai_usage_records(
                id, call_id, project_id, task_type, provider, model,
                prompt_tokens, completion_tokens, cached_tokens, total_tokens,
                measurement_status, allocation_status, outcome_status,
                created_at, updated_at
            ) VALUES (
                'unknown-id', 'unknown-call', NULL, 'legacy', 'openai', 'custom',
                NULL, NULL, NULL, NULL, 'unknown', 'unallocated', 'error',
                CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
            )"""
        )

    refused = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert refused.returncode != 0
    assert "cannot downgrade while usage records contain data unsupported" in refused.stderr

    with sqlite3.connect(db_path) as db:
        db.execute("DELETE FROM ai_usage_records WHERE call_id='unknown-call'")
        db.execute(
            """INSERT INTO ai_usage_records(
                id, call_id, project_id, task_type, provider, model,
                prompt_tokens, completion_tokens, cached_tokens, total_tokens,
                measurement_status, allocation_status, outcome_status,
                provider_request_id, created_at, updated_at
            ) VALUES (
                'error-id', 'error-call', 'old-project', 'agent', 'openai', 'gpt-4o-mini',
                10, 5, 0, 15, 'measured', 'allocated', 'error',
                'provider-error-123', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
            )"""
        )
    refused_error_downgrade = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert refused_error_downgrade.returncode != 0
    assert (
        "cannot downgrade while usage records contain data unsupported"
        in refused_error_downgrade.stderr
    )

    with sqlite3.connect(db_path) as db:
        db.execute("DELETE FROM ai_usage_records WHERE call_id='error-call'")
    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(ai_usage_records)")}
        assert "outcome_status" not in columns
        assert db.execute(
            "SELECT call_id, prompt_tokens, completion_tokens FROM ai_usage_records"
        ).fetchone() == ("old-call", 10, 5)
