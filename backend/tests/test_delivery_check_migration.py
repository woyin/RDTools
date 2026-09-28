"""CI-attempt migration preserves existing issues and is independently reversible."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0006"
REVISION = "20260928_0007"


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


@pytest.mark.ai_native_ci
def test_delivery_check_migration_adds_attempts_and_issue_link_without_rewriting_old_rows(
    tmp_path: Path,
):
    db_path = tmp_path / "delivery-checks.db"
    with sqlite3.connect(db_path) as db:
        db.executescript(
            """
            CREATE TABLE issues (
                id CHAR(32) PRIMARY KEY,
                issue_key VARCHAR(80) NOT NULL,
                project_id CHAR(32) NOT NULL,
                reporter_id CHAR(32) NOT NULL,
                issue_type VARCHAR(50),
                summary VARCHAR(500) NOT NULL,
                description TEXT,
                status VARCHAR(50),
                priority VARCHAR(50)
            );
            CREATE TABLE work_items (id CHAR(32) PRIMARY KEY);
            CREATE TABLE integrations (id CHAR(32) PRIMARY KEY);
            CREATE TABLE repositories (id CHAR(32) PRIMARY KEY);
            CREATE TABLE delivery_publication_intents (id CHAR(32) PRIMARY KEY);
            CREATE TABLE alembic_version (
                version_num VARCHAR(32) NOT NULL PRIMARY KEY
            );
            INSERT INTO alembic_version(version_num) VALUES ('20260928_0006');
            INSERT INTO issues(
                id, issue_key, project_id, reporter_id, summary, status, priority
            ) VALUES ('old-issue', 'OLD-1', 'project', 'reporter', 'legacy issue', 'open', 'low');
            """
        )

    upgraded = _alembic(db_path, "upgrade", REVISION)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    with sqlite3.connect(db_path) as db:
        check_columns = {row[1] for row in db.execute("PRAGMA table_info(delivery_check_attempts)")}
        assert {
            "repository_id",
            "pull_request_number",
            "head_sha",
            "check_name",
            "provider_run_id",
            "attempt_number",
            "check_status",
            "completed_at",
        } <= check_columns
        publication_columns = {
            row[1] for row in db.execute("PRAGMA table_info(delivery_publication_intents)")
        }
        assert {"provider_head_sha", "provider_head_observed_at"} <= publication_columns
        issue_columns = {row[1] for row in db.execute("PRAGMA table_info(issues)")}
        assert {"related_work_item_id", "source_key"} <= issue_columns
        assert db.execute(
            "SELECT issue_key, summary FROM issues WHERE id = 'old-issue'"
        ).fetchone() == ("OLD-1", "legacy issue")

    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        tables = {
            row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "delivery_check_attempts" not in tables
        issue_columns = {row[1] for row in db.execute("PRAGMA table_info(issues)")}
        assert "related_work_item_id" not in issue_columns
        assert "source_key" not in issue_columns
        assert db.execute(
            "SELECT issue_key, summary FROM issues WHERE id = 'old-issue'"
        ).fetchone() == ("OLD-1", "legacy issue")
