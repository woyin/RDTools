"""Approval manifest migration preserves existing approvals."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0004"
MANIFEST_REVISION = "20260928_0005"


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


@pytest.mark.ai_native_approval
def test_approval_manifest_migration_round_trips_existing_rows(tmp_path: Path):
    db_path = tmp_path / "approval-manifest.db"
    with sqlite3.connect(db_path) as db:
        db.executescript(
            """
            CREATE TABLE approval_requests (
                id CHAR(32) PRIMARY KEY,
                title VARCHAR(500) NOT NULL,
                status VARCHAR(50) NOT NULL
            );
            CREATE TABLE alembic_version (
                version_num VARCHAR(32) NOT NULL PRIMARY KEY
            );
            INSERT INTO alembic_version(version_num) VALUES ('20260928_0004');
            INSERT INTO approval_requests(id, title, status)
                VALUES ('approval-1', 'legacy approval', 'approved');
            """
        )

    upgraded = _alembic(db_path, "upgrade", MANIFEST_REVISION)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(approval_requests)")}
        assert {"approval_manifest_json", "approval_manifest_hash"} <= columns
        assert db.execute(
            "SELECT approval_manifest_json, approval_manifest_hash, status "
            "FROM approval_requests WHERE id = 'approval-1'"
        ).fetchone() == (None, None, "approved")

    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(approval_requests)")}
        assert "approval_manifest_json" not in columns
        assert db.execute(
            "SELECT id, status FROM approval_requests WHERE id = 'approval-1'"
        ).fetchone() == ("approval-1", "approved")
