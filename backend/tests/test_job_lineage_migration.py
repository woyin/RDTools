"""Backfill only unambiguous, same-project run references from legacy jobs."""

import json
import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path


def alembic(db_path, *args):
    return subprocess.run([sys.executable, "-m", "alembic", *args],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "RDTOOLS_DATABASE__URL": f"sqlite+aiosqlite:///{db_path}"},
        capture_output=True, text=True)


def test_legacy_payload_backfill_preserves_ambiguous_rows_and_blocks_lossy_downgrade(tmp_path):
    path = tmp_path / "lineage.db"
    prepared = alembic(path, "upgrade", "e19a42cf730b")
    assert prepared.returncode == 0, prepared.stderr
    project, foreign_project, run, user = [uuid.uuid4() for _ in range(4)]
    payloads = [
        {"run_id": str(run)},
        {"run_id": str(run), "agent_run_id": str(uuid.uuid4())},
        {"run_id": str(uuid.uuid4())},
        {"run_id": "invalid"},
        {"run_id": str(run), "project_id": str(foreign_project)},
        {"run_id": str(run), "coding_run_id": str(run)},
        {},
    ]
    ids = [uuid.uuid4().hex for _ in payloads]
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO agent_runs (id, project_id, user_id, goal) VALUES (?, ?, ?, 'legacy')", (run.hex, project.hex, user.hex))
        for job_id, payload in zip(ids, payloads):
            db.execute("INSERT INTO execution_jobs (id, project_id, action, payload, status, cancel_requested, attempt_count) VALUES (?, ?, 'agent_run', ?, 'pending', 0, 0)",
                       (job_id, project.hex, json.dumps(payload)))
        foreign_job = uuid.uuid4().hex
        db.execute("INSERT INTO execution_jobs (id, project_id, action, payload, status, cancel_requested, attempt_count) VALUES (?, ?, 'agent_run', ?, 'pending', 0, 0)",
                   (foreign_job, foreign_project.hex, json.dumps({"run_id": str(run)})))
        coding_run, coding_job = uuid.uuid4(), uuid.uuid4()
        db.execute("INSERT INTO coding_agent_runs (id, project_id, user_id, agent_name, prompt, workspace_path, status) VALUES (?, ?, ?, 'test', 'code', '/tmp/test', 'pending')", (coding_run.hex, project.hex, user.hex))
        db.execute("INSERT INTO execution_jobs (id, project_id, action, payload, status, cancel_requested, attempt_count) VALUES (?, ?, 'coding_run', ?, 'pending', 0, 0)", (coding_job.hex, project.hex, json.dumps({"coding_run_id": str(coding_run)})))
    upgraded = alembic(path, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    with sqlite3.connect(path) as db:
        rows = {row[0]: row[1:] for row in db.execute("SELECT id, agent_run_id, lineage_status, payload FROM execution_jobs")}
        coding_binding = db.execute("SELECT agent_run_id, coding_run_id, lineage_status FROM execution_jobs WHERE id = ?", (coding_job.hex,)).fetchone()
    assert coding_binding == (None, coding_run.hex, "bound")
    assert len(rows) == len(payloads) + 2
    assert rows[ids[0]][:2] == (run.hex, "bound")
    for job_id in ids[1:] + [foreign_job]:
        assert rows[job_id][:2] == (None, "legacy_unresolved")
    for job_id, payload in zip(ids, payloads):
        assert json.loads(rows[job_id][2]) == payload
    rejected = alembic(path, "downgrade", "e19a42cf730b")
    assert rejected.returncode != 0
    assert "cannot discard persisted execution lineage" in rejected.stderr
    # SQLite may have committed earlier, lossless batch downgrades before
    # reaching the protected lineage migration. Restore head before checking
    # metadata; the guard promises to preserve lineage, not transactional DDL.
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT agent_run_id, lineage_status FROM execution_jobs WHERE id = ?", (ids[0],)).fetchone() == (run.hex, "bound")
    restored = alembic(path, "upgrade", "head")
    assert restored.returncode == 0, restored.stderr
    checked = alembic(path, "check")
    assert checked.returncode == 0, checked.stdout + checked.stderr
