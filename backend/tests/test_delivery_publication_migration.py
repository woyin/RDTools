"""Publication-intent migration is additive to legacy local-only results."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0005"
PUBLICATION_REVISION = "20260928_0006"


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


@pytest.mark.ai_native_publication
def test_publication_migration_adds_ledger_and_preserves_local_results(tmp_path: Path):
    db_path = tmp_path / "publication-intents.db"
    with sqlite3.connect(db_path) as db:
        db.executescript(
            """
            CREATE TABLE agent_runs (
                id CHAR(32) PRIMARY KEY,
                answer TEXT,
                status VARCHAR(50) NOT NULL
            );
            CREATE TABLE alembic_version (
                version_num VARCHAR(32) NOT NULL PRIMARY KEY
            );
            INSERT INTO alembic_version(version_num) VALUES ('20260928_0005');
            INSERT INTO agent_runs(id, answer, status)
                VALUES ('run-local', '{"local_only":true}', 'completed');
            """
        )

    upgraded = _alembic(db_path, "upgrade", PUBLICATION_REVISION)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(delivery_publication_intents)")}
        assert {
            "operation_id",
            "request_hash",
            "external_marker",
            "approval_id",
            "artifact_id",
            "status",
            "publication_branch",
            "artifact_sha256",
            "workspace_tree_digest",
            "provider_pr_id",
            "provider_pr_url",
            "lease_token",
            "lease_expires_at",
        } <= columns
        assert db.execute(
            "SELECT answer, status FROM agent_runs WHERE id = 'run-local'"
        ).fetchone() == ('{"local_only":true}', "completed")

    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        tables = {
            row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "delivery_publication_intents" not in tables
        assert db.execute("SELECT answer FROM agent_runs WHERE id = 'run-local'").fetchone() == (
            '{"local_only":true}',
        )
