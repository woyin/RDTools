"""Integration tests for the AI schedule suggestion schema migration."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from tests.migration_support import MigrationDbCache, run_alembic as _alembic


def _column_type(db_path: Path) -> str:
    with sqlite3.connect(db_path) as connection:
        row = connection.execute(
            "SELECT type FROM pragma_table_info('ai_schedule_suggestions') "
            "WHERE name = 'suggestion'"
        ).fetchone()
    assert row is not None
    return str(row[0])


def _migration_version(db_path: Path) -> str:
    with sqlite3.connect(db_path) as connection:
        row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    assert row is not None
    return str(row[0])


def test_fresh_upgrade_uses_json_and_passes_check(
    tmp_path: Path, migration_db_cache: MigrationDbCache
) -> None:
    db_path = tmp_path / "fresh.db"

    heads = _alembic(db_path, "heads")
    assert heads.returncode == 0, heads.stderr
    head_revision = heads.stdout.split()[0]

    # Fresh-chain coverage (empty -> head, then check) is deliberately kept
    # uncached in test_actor_foundation_migration; this test reuses the
    # session cache copy of that same head state.
    migration_db_cache.copy("head", db_path)
    upgraded = _alembic(db_path, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    checked = _alembic(db_path, "check")

    assert checked.returncode == 0, checked.stderr
    assert _column_type(db_path) == "JSON"
    assert _migration_version(db_path) == head_revision


def test_upgrade_rejects_invalid_legacy_payload_without_mutating_schema(
    tmp_path: Path,
    migration_db_cache: MigrationDbCache,
) -> None:
    db_path = tmp_path / "legacy.db"

    migration_db_cache.copy("01a4a4ac7091", db_path)
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO ai_schedule_suggestions "
            "(id, project_id, suggested_by, suggestion) "
            "VALUES (?, ?, ?, ?)",
            ("invalid-payload", "project", "user", "not-json"),
        )
        connection.commit()

    failed = _alembic(db_path, "upgrade", "head")

    assert failed.returncode != 0
    assert "invalid-payload" in f"{failed.stdout}\n{failed.stderr}"
    assert _column_type(db_path) == "TEXT"
    assert _migration_version(db_path) == "01a4a4ac7091"


def test_upgrade_converts_valid_legacy_payload_and_downgrade_restores_text(
    tmp_path: Path,
    migration_db_cache: MigrationDbCache,
) -> None:
    db_path = tmp_path / "valid-legacy.db"

    migration_db_cache.copy("01a4a4ac7091", db_path)
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO ai_schedule_suggestions "
            "(id, project_id, suggested_by, suggestion) "
            "VALUES (?, ?, ?, ?)",
            ("valid-payload", "project", "user", '{"plan": []}'),
        )
        connection.commit()

    upgraded = _alembic(db_path, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    with sqlite3.connect(db_path) as connection:
        row = connection.execute(
            "SELECT suggestion FROM ai_schedule_suggestions WHERE id = ?",
            ("valid-payload",),
        ).fetchone()
    assert row == ('{"plan": []}',)

    downgraded = _alembic(db_path, "downgrade", "01a4a4ac7091")
    assert downgraded.returncode == 0, downgraded.stderr
    assert _column_type(db_path) == "TEXT"
    assert _migration_version(db_path) == "01a4a4ac7091"
