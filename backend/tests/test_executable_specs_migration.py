"""Legacy verification survives migration as history, never as current evidence."""

import sqlite3

from tests.migration_support import MigrationDbCache, run_alembic as alembic


def test_upgrade_preserves_legacy_rules_without_attesting_them(
    tmp_path, migration_db_cache: MigrationDbCache
):
    db_path = tmp_path / "legacy-specs.db"
    migration_db_cache.copy("b8c4d0e2f6a3", db_path)
    with sqlite3.connect(db_path) as db:
        # This deliberately obsolete payload is preserved, not silently repaired
        # or hashed as if it had passed the new strict assertion schema.
        db.execute(
            "INSERT INTO executable_specs "
            "(id, work_item_id, rule_id, given_clause, when_clause, then_clause, "
            "assertion_type, assertion_payload, auto_verifiable, status, last_verified_at) "
            "VALUES (?, ?, ?, '', '', 'status matches', 'api_contract', ?, 1, 'passed', ?)",
            ("old-spec", "old-item", "stable-rule", '{"expected": 200}', "2026-09-25 10:00:00"),
        )
    upgraded = alembic(db_path, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    with sqlite3.connect(db_path) as db:
        row = db.execute(
            "SELECT rule_id, assertion_payload, status, last_verified_at, "
            "content_hash, rule_version, verification_method, auto_verifiable "
            "FROM executable_specs WHERE id = 'old-spec'"
        ).fetchone()
    assert row == (
        "stable-rule", '{"expected": 200}', "legacy_unverified", "2026-09-25 10:00:00",
        None, 1, "automated", 0,
    )
    checked = alembic(db_path, "check")
    assert checked.returncode == 0, checked.stdout + checked.stderr
