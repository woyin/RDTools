"""The webhook inbox migration preserves existing receipt history on SQLite."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0002"
INBOX_REVISION = "20260928_0003"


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


@pytest.mark.ai_native_webhook
def test_delivery_webhook_inbox_migration_round_trips_existing_rows(tmp_path: Path):
    db_path = tmp_path / "webhook-inbox.db"
    with sqlite3.connect(db_path) as db:
        db.executescript(
            """
            CREATE TABLE integrations (id CHAR(32) PRIMARY KEY);
            CREATE TABLE delivery_webhook_events (
                id CHAR(32) PRIMARY KEY,
                integration_id CHAR(32) NOT NULL,
                provider VARCHAR(50) NOT NULL,
                delivery_id VARCHAR(255) NOT NULL,
                event_type VARCHAR(100) NOT NULL,
                payload_hash VARCHAR(64) NOT NULL,
                status VARCHAR(50) DEFAULT 'processed' NOT NULL,
                error_detail TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
                CONSTRAINT uq_delivery_webhook_events_id UNIQUE (integration_id, delivery_id),
                FOREIGN KEY(integration_id) REFERENCES integrations(id) ON DELETE CASCADE
            );
            CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY);
            INSERT INTO alembic_version(version_num) VALUES ('20260928_0002');
            INSERT INTO integrations(id) VALUES ('integration-1');
            INSERT INTO delivery_webhook_events
                (id, integration_id, provider, delivery_id, event_type, payload_hash, status)
            VALUES ('event-1', 'integration-1', 'github', 'delivery-1', 'push', 'abc', 'processed');
            """
        )

    upgraded = _alembic(db_path, "upgrade", INBOX_REVISION)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(delivery_webhook_events)")}
        assert {
            "payload", "attempt_count", "available_at", "lease_owner", "lease_token",
            "lease_expires_at", "processed_at", "payload_expires_at",
        } <= columns
        row = db.execute(
            "SELECT status, attempt_count FROM delivery_webhook_events WHERE id = 'event-1'"
        ).fetchone()
        assert row == ("processed", 0)

    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(delivery_webhook_events)")}
        assert "payload" not in columns
        assert db.execute(
            "SELECT status FROM delivery_webhook_events WHERE id = 'event-1'"
        ).fetchone() == ("processed",)

    restored = _alembic(db_path, "upgrade", INBOX_REVISION)
    assert restored.returncode == 0, restored.stderr or restored.stdout
