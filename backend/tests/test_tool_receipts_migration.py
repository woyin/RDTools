"""Receipt migration preserves old steps without inventing operation identity."""

import sqlite3
from tests.test_executable_specs_migration import alembic


def test_tool_receipt_upgrade_keeps_legacy_steps_and_blocks_lossy_downgrade(tmp_path):
    database = tmp_path / "legacy-tools.db"
    prepared = alembic(database, "upgrade", "c3187ad460e2")
    assert prepared.returncode == 0, prepared.stderr
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO agent_run_steps (id, run_id, \"index\", tool, observation, classification, step_status) "
                   "VALUES ('legacy-step', 'legacy-run', 0, 'create_work_item', 'old result', 'idempotent_write', 'completed')")
    upgraded = alembic(database, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    with sqlite3.connect(database) as db:
        row = db.execute("SELECT observation, operation_id, input_hash, effect_receipt FROM agent_run_steps WHERE id='legacy-step'").fetchone()
        assert row == ("old result", None, None, None)
    checked = alembic(database, "check")
    assert checked.returncode == 0, checked.stdout + checked.stderr
    with sqlite3.connect(database) as db:
        db.execute("UPDATE agent_run_steps SET operation_id='protected-operation' WHERE id='legacy-step'")
    denied = alembic(database, "downgrade", "c3187ad460e2")
    assert denied.returncode != 0
    assert "cannot discard durable operation receipts" in denied.stderr
