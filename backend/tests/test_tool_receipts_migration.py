"""Receipt migration preserves old steps without inventing operation identity."""

import sqlite3

from tests.migration_support import MigrationDbCache, run_alembic as alembic


def test_tool_receipt_upgrade_keeps_legacy_steps_and_blocks_lossy_downgrade(
    tmp_path, migration_db_cache: MigrationDbCache
):
    database = tmp_path / "legacy-tools.db"
    migration_db_cache.copy("c3187ad460e2", database)
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO agent_run_steps (id, run_id, \"index\", tool, observation, classification, step_status) "
                   "VALUES ('legacy-step', 'legacy-run', 0, 'create_work_item', 'old result', 'idempotent_write', 'completed')")
    upgraded = alembic(database, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    with sqlite3.connect(database) as db:
        row = db.execute("SELECT observation, operation_id, input_hash, effect_receipt, effect_attempt_id FROM agent_run_steps WHERE id='legacy-step'").fetchone()
        assert row == ("old result", None, None, None, None)
    checked = alembic(database, "check")
    assert checked.returncode == 0, checked.stdout + checked.stderr
    with sqlite3.connect(database) as db:
        db.execute("UPDATE agent_run_steps SET operation_id='protected-operation' WHERE id='legacy-step'")
    denied = alembic(database, "downgrade", "c3187ad460e2")
    assert denied.returncode != 0
    assert "cannot discard durable operation receipts" in denied.stderr


def test_completed_attempt_lineage_cannot_be_downgraded_away(
    tmp_path, migration_db_cache: MigrationDbCache
):
    database = tmp_path / "effect-attempt.db"
    migration_db_cache.copy("head", database)
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO agent_run_steps (id, run_id, \"index\", effect_attempt_id) "
                   "VALUES ('completed', 'run', 0, 'attempt')")
    denied = alembic(database, "downgrade", "d47a61be209f")
    assert denied.returncode != 0
    assert "cannot discard completed tool attempt lineage" in denied.stderr


def test_coding_attempt_workspace_migration_round_trips_empty_schema(
    tmp_path, migration_db_cache: MigrationDbCache
):
    database = tmp_path / "coding-attempt-workspace.db"
    migration_db_cache.copy("e8d6179f2a43", database)
    restored = alembic(database, "upgrade", "head")
    assert restored.returncode == 0, restored.stderr
    with sqlite3.connect(database) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(execution_attempts)")}
        assert "workspace_path" in columns
    downgraded = alembic(database, "downgrade", "e8d6179f2a43")
    assert downgraded.returncode == 0, downgraded.stderr
    with sqlite3.connect(database) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(execution_attempts)")}
        assert "workspace_path" not in columns
    restored = alembic(database, "upgrade", "head")
    assert restored.returncode == 0, restored.stderr
    checked = alembic(database, "check")
    assert checked.returncode == 0, checked.stdout + checked.stderr
