"""The delivery receipt migration preserves legacy artifact rows."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0003"
RECEIPT_REVISION = "20260928_0004"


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


@pytest.mark.ai_native_delivery
def test_delivery_artifact_receipt_migration_preserves_existing_rows(tmp_path: Path):
    db_path = tmp_path / "delivery-artifact-receipts.db"
    with sqlite3.connect(db_path) as db:
        db.executescript(
            """
            CREATE TABLE execution_attempts (id CHAR(32) PRIMARY KEY);
            CREATE TABLE work_items (id CHAR(32) PRIMARY KEY);
            CREATE TABLE repositories (id CHAR(32) PRIMARY KEY);
            CREATE TABLE delivery_artifacts (
                id CHAR(32) PRIMARY KEY,
                project_id CHAR(32) NOT NULL,
                run_id CHAR(32),
                attempt INTEGER NOT NULL,
                created_by CHAR(32) NOT NULL,
                kind VARCHAR(50) NOT NULL,
                base_revision VARCHAR(64),
                head_revision VARCHAR(64),
                target_tree VARCHAR(64),
                sha256 VARCHAR(64) NOT NULL,
                size_bytes INTEGER NOT NULL,
                storage_path VARCHAR(1000) NOT NULL,
                manifest JSON,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
            );
            CREATE INDEX ix_delivery_artifacts_project_created
                ON delivery_artifacts(project_id, created_at);
            CREATE INDEX ix_delivery_artifacts_project_id ON delivery_artifacts(project_id);
            CREATE INDEX ix_delivery_artifacts_run_id ON delivery_artifacts(run_id);
            CREATE INDEX ix_delivery_artifacts_sha256 ON delivery_artifacts(sha256);
            CREATE TABLE alembic_version (
                version_num VARCHAR(32) NOT NULL PRIMARY KEY
            );
            INSERT INTO alembic_version(version_num) VALUES ('20260928_0003');
            INSERT INTO delivery_artifacts
                (id, project_id, attempt, created_by, kind, sha256, size_bytes, storage_path)
            VALUES ('artifact-1', 'project-1', 1, 'user-1', 'diff', 'abc', 3, '/old/path');
            """
        )

    upgraded = _alembic(db_path, "upgrade", RECEIPT_REVISION)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(delivery_artifacts)")}
        assert {
            "attempt_id", "work_item_id", "repository_id", "input_version",
            "trust_source", "operation_id", "request_hash",
        } <= columns
        assert db.execute(
            "SELECT trust_source, operation_id FROM delivery_artifacts WHERE id = 'artifact-1'"
        ).fetchone() == ("self_reported", None)
        indexes = [
            row[1] for row in db.execute("PRAGMA index_list(delivery_artifacts)")
            if row[2]
        ]
        assert any(
            [column[2] for column in db.execute(f"PRAGMA index_info('{index_name}')")]
            == ["created_by", "operation_id"]
            for index_name in indexes
        )

    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(delivery_artifacts)")}
        assert "trust_source" not in columns
        assert db.execute(
            "SELECT id, sha256 FROM delivery_artifacts WHERE id = 'artifact-1'"
        ).fetchone() == ("artifact-1", "abc")
