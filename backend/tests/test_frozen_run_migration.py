"""The frozen-input migration upgrades and downgrades from its immediate parent."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "ad6d0209c56b"
FROZEN_RUN_REVISION = "fa17b30182ce"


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
            CREATE TABLE context_bundles (id CHAR(32) PRIMARY KEY);
            CREATE TABLE agent_runs (id CHAR(32) PRIMARY KEY);
            CREATE TABLE coding_agent_runs (id CHAR(32) PRIMARY KEY);
            CREATE TABLE alembic_version (
                version_num VARCHAR(32) NOT NULL PRIMARY KEY
            );
            """
        )
        db.execute(
            "INSERT INTO alembic_version (version_num) VALUES (?)",
            (PARENT_REVISION,),
        )


def _columns(db_path: Path, table: str) -> set[str]:
    with sqlite3.connect(db_path) as db:
        return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def test_frozen_run_fields_migration_round_trips(tmp_path: Path):
    db_path = tmp_path / "frozen-run.db"
    _stamp_parent_schema(db_path)

    upgraded = _alembic(db_path, "upgrade", FROZEN_RUN_REVISION)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    assert {"context_bundle_id", "authorization_snapshot"} <= _columns(db_path, "agent_runs")
    assert {
        "context_bundle_id", "authorization_snapshot", "input_version",
    } <= _columns(db_path, "coding_agent_runs")
    with sqlite3.connect(db_path) as db:
        agent_indexes = {row[1] for row in db.execute("PRAGMA index_list(agent_runs)")}
        coding_indexes = {
            row[1] for row in db.execute("PRAGMA index_list(coding_agent_runs)")
        }
        assert "ix_agent_runs_context_bundle_id" in agent_indexes
        assert "ix_coding_agent_runs_context_bundle_id" in coding_indexes
        assert {
            row[2] for row in db.execute("PRAGMA foreign_key_list(agent_runs)")
        } == {"context_bundles"}
        assert {
            row[2] for row in db.execute("PRAGMA foreign_key_list(coding_agent_runs)")
        } == {"context_bundles"}

    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    assert "context_bundle_id" not in _columns(db_path, "agent_runs")
    assert "authorization_snapshot" not in _columns(db_path, "agent_runs")
    assert not {"context_bundle_id", "authorization_snapshot", "input_version"} & _columns(
        db_path, "coding_agent_runs"
    )

    restored = _alembic(db_path, "upgrade", FROZEN_RUN_REVISION)
    assert restored.returncode == 0, restored.stderr or restored.stdout
