"""The decision-metrics migration preserves unclassified historical events."""

from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

from tests.migration_support import MigrationDbCache, run_alembic as _alembic


PARENT_REVISION = "fa17b30182ce"


def _seed_parent_state(db_path: Path, cache: MigrationDbCache) -> str:
    # Build the parent schema through the real migration chain. A real
    # database at PARENT_REVISION already contains every table later
    # migrations batch-alter (execution_jobs, delivery_webhook_events, ...),
    # so only the chain itself can represent that state faithfully.
    cache.copy(PARENT_REVISION, db_path)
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
    migration_db_cache: MigrationDbCache,
):
    db_path = tmp_path / "decision-metrics.db"
    event_id = _seed_parent_state(db_path, migration_db_cache)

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
