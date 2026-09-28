"""The decision-metrics migration preserves unclassified historical events."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import uuid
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


def _seed_parent_state(db_path: Path) -> str:
    # Build the parent schema through the real migration chain. A real
    # database at PARENT_REVISION already contains every table later
    # migrations batch-alter (execution_jobs, delivery_webhook_events, ...),
    # so only the chain itself can represent that state faithfully.
    prepared = _alembic(db_path, "upgrade", PARENT_REVISION)
    assert prepared.returncode == 0, prepared.stderr or prepared.stdout
    event_id = uuid.uuid4().hex
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO ai_decision_events (id, subject_type, subject_id, decision) "
            "VALUES (?, ?, ?, ?)",
            (event_id, "legacy", uuid.uuid4().hex, "accepted"),
        )
    return event_id


def test_decision_metrics_migration_round_trips_without_backfilling_legacy_rows(
    tmp_path: Path,
):
    db_path = tmp_path / "decision-metrics.db"
    event_id = _seed_parent_state(db_path)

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
            (event_id,),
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
            "SELECT decision FROM ai_decision_events WHERE id = ?", (event_id,)
        ).fetchone() == ("accepted",)
