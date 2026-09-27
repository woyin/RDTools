"""The decision-metrics migration preserves unclassified historical events."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "fa17b30182ce"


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
            CREATE TABLE users (id CHAR(32) PRIMARY KEY);
            CREATE TABLE ai_decision_events (
                id CHAR(32) PRIMARY KEY,
                subject_type VARCHAR(50) NOT NULL,
                subject_id CHAR(32) NOT NULL,
                decision VARCHAR(20) NOT NULL,
                user_id CHAR(32),
                note TEXT,
                decided_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE INDEX ix_ai_decision_events_subject_type
                ON ai_decision_events(subject_type);
            CREATE INDEX ix_ai_decision_events_subject_id
                ON ai_decision_events(subject_id);
            CREATE INDEX ix_ai_decision_events_user_id
                ON ai_decision_events(user_id);
            CREATE INDEX ix_ai_decision_events_decided_at
                ON ai_decision_events(decided_at);
            CREATE TABLE alembic_version (
                version_num VARCHAR(32) NOT NULL PRIMARY KEY
            );
            """
        )
        db.execute(
            "INSERT INTO ai_decision_events (id, subject_type, subject_id, decision) "
            "VALUES (?, ?, ?, ?)",
            ("a" * 32, "legacy", "b" * 32, "accepted"),
        )
        db.execute(
            "INSERT INTO alembic_version (version_num) VALUES (?)",
            (PARENT_REVISION,),
        )


def test_decision_metrics_migration_round_trips_without_backfilling_legacy_rows(
    tmp_path: Path,
):
    db_path = tmp_path / "decision-metrics.db"
    _stamp_parent_schema(db_path)

    upgraded = _alembic(db_path, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(ai_decision_events)")}
        assert {
            "project_id", "generation_batch_id", "task_type", "prompt_version", "generated_at",
        } <= columns
        legacy = db.execute(
            "SELECT project_id, generation_batch_id, task_type, prompt_version, generated_at "
            "FROM ai_decision_events WHERE id = ?",
            ("a" * 32,),
        ).fetchone()
        assert legacy == (None, None, None, None, None)
        indexes = {
            row[1] for row in db.execute("PRAGMA index_list(ai_decision_events)")
        }
        assert "ix_ai_decision_events_project_id" in indexes
        assert "ix_ai_decision_events_generation_batch_id" in indexes

    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(ai_decision_events)")}
        assert not {
            "project_id", "generation_batch_id", "task_type", "prompt_version", "generated_at",
        } & columns
        assert db.execute(
            "SELECT decision FROM ai_decision_events WHERE id = ?", ("a" * 32,)
        ).fetchone() == ("accepted",)
