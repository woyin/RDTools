"""Z2-T1: the single AI workflow migration (20261117_0040).

Every case starts from the parent revision's snapshot, so the assertions
cover exactly this revision's DDL, not the cumulative schema.
"""

import sqlite3

import pytest

from tests.migration_support import MigrationDbCache, run_alembic

PARENT = "20261001_0035"


def _columns(path, table: str) -> dict[str, tuple]:
    with sqlite3.connect(path) as db:
        return {row[1]: row for row in db.execute(f"PRAGMA table_info({table})")}


def _table_sql(path, table: str) -> str:
    with sqlite3.connect(path) as db:
        row = db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()
    return row[0] if row else ""


@pytest.fixture
def upgraded(tmp_path, migration_db_cache: MigrationDbCache):
    path = tmp_path / "ai-workflow.db"
    migration_db_cache.copy(PARENT, path)
    result = run_alembic(path, "upgrade", "head")
    assert result.returncode == 0, result.stderr
    return path


def test_migration_creates_schedule_receipt_table(upgraded):
    columns = _columns(upgraded, "ai_schedule_adoptions")
    assert set(columns) == {
        "id",
        "created_at",
        "updated_at",
        "suggestion_id",
        "operation_id",
        "request_hash",
        "decided_by",
        "created_ids",
        "updated_ids",
        "quality_feedback",
    }
    # Only the new feedback column is nullable; the receipt facts are required.
    assert columns["quality_feedback"][3] == 0
    assert columns["suggestion_id"][3] == 1
    assert columns["operation_id"][3] == 1
    assert columns["request_hash"][3] == 1
    assert columns["decided_by"][3] == 1
    assert columns["id"][5] == 1
    current = run_alembic(upgraded, "current")
    assert current.returncode == 0, current.stderr
    assert "20261117_0040 (head)" in current.stdout


def test_migration_creates_evidence_table(upgraded):
    columns = _columns(upgraded, "work_item_acceptance_evidence")
    assert set(columns) == {
        "id",
        "created_at",
        "updated_at",
        "project_id",
        "work_item_id",
        "kind",
        "url",
        "title",
        "sha",
        "test_name",
        "test_status",
        "verdict",
        "note",
        "fingerprint",
        "work_item_revision",
        "created_by",
    }
    for required in ("project_id", "work_item_id", "kind", "fingerprint", "created_by"):
        assert columns[required][3] == 1, required
    assert columns["work_item_revision"][3] == 1
    assert columns["id"][5] == 1


def test_migration_adds_quality_feedback_column(
    tmp_path, migration_db_cache: MigrationDbCache
):
    path = tmp_path / "ai-workflow-legacy.db"
    migration_db_cache.copy(PARENT, path)
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO ai_draft_adoptions "
            "(id, draft_id, decision, decided_by, feedback) VALUES (?, ?, ?, ?, ?)",
            ("legacy-adoption", "legacy-draft", 1, "legacy-user", "决策备注原文"),
        )
    result = run_alembic(path, "upgrade", "head")
    assert result.returncode == 0, result.stderr
    columns = _columns(path, "ai_draft_adoptions")
    assert "quality_feedback" in columns
    assert columns["quality_feedback"][3] == 0
    # The original feedback column keeps its meaning and its value.
    assert "feedback" in columns
    with sqlite3.connect(path) as db:
        row = db.execute(
            "SELECT feedback, quality_feedback FROM ai_draft_adoptions WHERE id = ?",
            ("legacy-adoption",),
        ).fetchone()
    assert row == ("决策备注原文", None)


def test_migration_unique_constraints(upgraded):
    receipts_sql = _table_sql(upgraded, "ai_schedule_adoptions")
    evidence_sql = _table_sql(upgraded, "work_item_acceptance_evidence")
    assert "uq_ai_schedule_adoption_operation" in receipts_sql
    assert "uq_work_item_evidence_fingerprint" in evidence_sql

    with sqlite3.connect(upgraded) as db:
        db.execute(
            "INSERT INTO ai_schedule_adoptions "
            "(id, suggestion_id, operation_id, request_hash, decided_by) "
            "VALUES (?, ?, ?, ?, ?)",
            ("receipt-1", "suggestion-1", "op-1", "hash-1", "user-1"),
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO ai_schedule_adoptions "
                "(id, suggestion_id, operation_id, request_hash, decided_by) "
                "VALUES (?, ?, ?, ?, ?)",
                ("receipt-dup", "suggestion-1", "op-1", "hash-2", "user-2"),
            )
        # A second operation_id on the same suggestion is a distinct receipt.
        db.execute(
            "INSERT INTO ai_schedule_adoptions "
            "(id, suggestion_id, operation_id, request_hash, decided_by) "
            "VALUES (?, ?, ?, ?, ?)",
            ("receipt-2", "suggestion-1", "op-2", "hash-2", "user-1"),
        )

        db.execute(
            "INSERT INTO work_item_acceptance_evidence "
            "(id, project_id, work_item_id, kind, fingerprint, work_item_revision, created_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("evidence-1", "project-1", "item-1", "commit", "fp-1", 3, "user-1"),
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO work_item_acceptance_evidence "
                "(id, project_id, work_item_id, kind, fingerprint, work_item_revision, created_by) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("evidence-dup", "project-1", "item-1", "commit", "fp-1", 3, "user-2"),
            )
        # The fingerprint is scoped to one work item, not to the whole table.
        db.execute(
            "INSERT INTO work_item_acceptance_evidence "
            "(id, project_id, work_item_id, kind, fingerprint, work_item_revision, created_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("evidence-2", "project-1", "item-2", "commit", "fp-1", 4, "user-1"),
        )


def test_migration_downgrade_refuses_to_drop_rows(
    tmp_path, migration_db_cache: MigrationDbCache
):
    # A schedule receipt blocks the downgrade.
    receipts_path = tmp_path / "ai-workflow-receipts.db"
    migration_db_cache.copy(PARENT, receipts_path)
    assert run_alembic(receipts_path, "upgrade", "head").returncode == 0
    with sqlite3.connect(receipts_path) as db:
        db.execute(
            "INSERT INTO ai_schedule_adoptions "
            "(id, suggestion_id, operation_id, request_hash, decided_by) "
            "VALUES (?, ?, ?, ?, ?)",
            ("receipt-1", "suggestion-1", "op-1", "hash-1", "user-1"),
        )
    refused = run_alembic(receipts_path, "downgrade", "-1")
    assert refused.returncode != 0
    assert "ai_schedule_adoptions" in (refused.stderr or refused.stdout)

    # The refusal runs before any DDL: the schema is still at head.
    assert "quality_feedback" in _columns(receipts_path, "ai_draft_adoptions")
    assert _columns(receipts_path, "ai_schedule_adoptions")
    assert _columns(receipts_path, "work_item_acceptance_evidence")
    current = run_alembic(receipts_path, "current")
    assert "20261117_0040 (head)" in current.stdout

    # Non-null quality feedback is refused too, never dropped silently.
    feedback_path = tmp_path / "ai-workflow-feedback.db"
    migration_db_cache.copy(PARENT, feedback_path)
    assert run_alembic(feedback_path, "upgrade", "head").returncode == 0
    with sqlite3.connect(feedback_path) as db:
        db.execute(
            "INSERT INTO ai_draft_adoptions "
            "(id, draft_id, decision, decided_by, quality_feedback) VALUES (?, ?, ?, ?, ?)",
            ("adoption-1", "draft-1", 1, "user-1", '{"usefulness":"useful"}'),
        )
    refused = run_alembic(feedback_path, "downgrade", "-1")
    assert refused.returncode != 0
    assert "quality_feedback" in (refused.stderr or refused.stdout)
    assert "quality_feedback" in _columns(feedback_path, "ai_draft_adoptions")

    # With no rows in the new schema the downgrade succeeds and is reversible.
    empty_path = tmp_path / "ai-workflow-empty.db"
    migration_db_cache.copy(PARENT, empty_path)
    assert run_alembic(empty_path, "upgrade", "head").returncode == 0
    dropped = run_alembic(empty_path, "downgrade", "-1")
    assert dropped.returncode == 0, dropped.stderr
    assert "quality_feedback" not in _columns(empty_path, "ai_draft_adoptions")
    assert not _columns(empty_path, "ai_schedule_adoptions")
    assert not _columns(empty_path, "work_item_acceptance_evidence")
    restored = run_alembic(empty_path, "upgrade", "head")
    assert restored.returncode == 0, restored.stderr
