"""The JR-M08 requirement-merge migration maps every requirement to a work item.

Covers the task card's acceptance items: per-field mapping (all types,
statuses, hierarchy, already-linked and unlinked rows), reference backfill
(test cases / drafts / sprint items), idempotency, and a downgrade
round-trip.  The migration itself is executed through the real alembic
chain (PARENT_REVISION = 20260928_0013).
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

import sqlalchemy as sa

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0013"
REVISION = "20260928_0014"

NEW_COLUMNS = (
    "requirement_kind",
    "business_value",
    "value_outcome",
    "value_metric",
    "stakeholder",
)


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


def _seed_parent_state(db_path: Path) -> dict[str, str]:
    """Build the parent schema through the real migration chain, then seed
    requirements of every kind the merge must understand."""

    prepared = _alembic(db_path, "upgrade", PARENT_REVISION)
    assert prepared.returncode == 0, prepared.stderr or prepared.stdout

    ids = {
        "owner": uuid.uuid4().hex,
        "project": uuid.uuid4().hex,
        "existing": uuid.uuid4().hex,
        "linked_target": uuid.uuid4().hex,
        "r1_epic": uuid.uuid4().hex,
        "r2_story": uuid.uuid4().hex,
        "r3_child": uuid.uuid4().hex,
        "r4_grandchild": uuid.uuid4().hex,
        "r5_linked": uuid.uuid4().hex,
        "r6_stakeholder": uuid.uuid4().hex,
        "case": uuid.uuid4().hex,
        "draft": uuid.uuid4().hex,
        "sprint": uuid.uuid4().hex,
        "sprint_item": uuid.uuid4().hex,
    }
    ts = "2026-09-01 00:00:00"
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO users (id, username, email, is_active, role, created_at, updated_at) "
            "VALUES (?, '迁移员', 'migrator@example.com', 1, 'owner', ?, ?)",
            (ids["owner"], ts, ts),
        )
        db.execute(
            "INSERT INTO projects (id, name, key, status, owner_id, next_work_item_number, "
            "created_at, updated_at) VALUES (?, '迁移项目', 'MIGR', 'active', ?, 3, ?, ?)",
            (ids["project"], ids["owner"], ts, ts),
        )
        # A pre-existing item (created outside requirements) with NULL rank.
        db.execute(
            "INSERT INTO work_items (id, project_id, number, title, type, status, priority, "
            "revision, reporter_id, created_at, updated_at) "
            "VALUES (?, ?, 1, '既有事项', 'task', 'needs_triage', 'medium', 1, ?, ?, ?)",
            (ids["existing"], ids["project"], ids["owner"], ts, ts),
        )
        # The target of an already-linked requirement.
        db.execute(
            "INSERT INTO work_items (id, project_id, number, title, description, type, status, "
            "priority, revision, reporter_id, created_at, updated_at) "
            "VALUES (?, ?, 2, '既有标题', '既有描述', 'story', 'in_progress', 'high', 1, ?, ?, ?)",
            (ids["linked_target"], ids["project"], ids["owner"], ts, ts),
        )
        requirements = [
            # (id, parent, work_item_link, title, description, type, priority,
            #  status, assignee, acceptance, notes, bv, vo, vm, sh, sort)
            (ids["r1_epic"], None, None, "北极星需求", "北极星描述", "business",
             "critical", "draft", None, "AC-1", "备注内容", "高", "留存", "7日留存", "运营", 1),
            (ids["r2_story"], None, None, "登录功能", "支持登录", "solution_functional",
             "high", "verified", ids["owner"], "AC-2", None, None, None, None, None, 2),
            (ids["r3_child"], ids["r1_epic"], None, "性能需求", "响应要快", "solution_non_functional",
             "medium", "rejected", None, None, None, None, None, None, None, 3),
            (ids["r4_grandchild"], ids["r3_child"], None, "过渡需求", "灰度过渡", "functional",
             "low", "draft", None, None, None, None, None, None, None, 4),
            (ids["r5_linked"], None, ids["linked_target"], "关联需求", "需求描述X", "transition",
             "critical", "approved", None, None, None, None, None, None, None, 5),
            (ids["r6_stakeholder"], None, None, "干系人需求", "运营后台", "stakeholder",
             "medium", "under_review", None, None, None, None, None, None, None, 6),
        ]
        for (rid, parent, link, title, desc, rtype, prio, status, assignee,
             acceptance, notes, bv, vo, vm, sh, sort) in requirements:
            db.execute(
                "INSERT INTO requirements (id, project_id, parent_id, work_item_id, title, "
                "description, type, priority, status, assignee_id, reporter_id, "
                "acceptance_criteria, notes, business_value, value_outcome, value_metric, "
                "stakeholder, sort_order, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (rid, ids["project"], parent, link, title, desc, rtype, prio, status,
                 assignee, ids["owner"], acceptance, notes, bv, vo, vm, sh, sort, ts, ts),
            )
        db.execute(
            "INSERT INTO test_cases (id, project_id, title, requirement_id, priority, status, "
            "type, ai_generated, created_at, updated_at) "
            "VALUES (?, ?, '登录用例', ?, 'medium', 'draft', 'functional', 0, ?, ?)",
            (ids["case"], ids["project"], ids["r2_story"], ts, ts),
        )
        db.execute(
            "INSERT INTO test_case_drafts (id, project_id, suggested_by, test_type, payload, "
            "revision, prompt_version, requirement_id, created_at, updated_at) "
            "VALUES (?, ?, ?, 'api', ?, 1, 'unknown', ?, ?, ?)",
            (ids["draft"], ids["project"], ids["owner"], json.dumps({"steps": []}),
             ids["r2_story"], ts, ts),
        )
        db.execute(
            "INSERT INTO sprints (id, project_id, name, status, created_at, updated_at) "
            "VALUES (?, ?, '迭代 1', 'planning', ?, ?)",
            (ids["sprint"], ids["project"], ts, ts),
        )
        db.execute(
            "INSERT INTO sprint_items (id, sprint_id, title, item_type, status, "
            "requirement_id, created_at, updated_at) "
            "VALUES (?, ?, '迭代内需求', 'task', 'todo', ?, ?, ?)",
            (ids["sprint_item"], ids["sprint"], ids["r2_story"], ts, ts),
        )
        db.commit()
    return ids


def _work_item(db: sqlite3.Connection, work_item_id: str) -> sqlite3.Row:
    row = db.execute(
        "SELECT * FROM work_items WHERE id = ?", (work_item_id,)
    ).fetchone()
    assert row is not None, f"work item {work_item_id} missing"
    return row


def test_requirement_merge_maps_every_field_and_backfills(tmp_path: Path):
    db_path = tmp_path / "requirement-merge.db"
    ids = _seed_parent_state(db_path)

    upgraded = _alembic(db_path, "upgrade", REVISION)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout

    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row

        # --- structure ---
        columns = {r["name"] for r in db.execute("PRAGMA table_info(work_items)")}
        assert set(NEW_COLUMNS) <= columns
        mapping_rows = db.execute(
            "SELECT legacy_id, work_item_id FROM legacy_id_map WHERE entity_type = 'requirement'"
        ).fetchall()
        assert len(mapping_rows) == 6
        assert len({r["legacy_id"] for r in mapping_rows}) == 6
        mapped = {r["legacy_id"]: r["work_item_id"] for r in mapping_rows}
        for key in ("r1_epic", "r2_story", "r3_child", "r4_grandchild", "r5_linked",
                    "r6_stakeholder"):
            assert ids[key] in mapped

        # --- R1: business epic, draft, notes section, value fields ---
        r1 = _work_item(db, mapped[ids["r1_epic"]])
        assert r1["type"] == "epic"
        assert r1["status"] == "needs_triage"
        assert r1["requirement_kind"] == "business"
        assert r1["title"] == "北极星需求"
        assert r1["acceptance_criteria"] == "AC-1"
        assert r1["business_value"] == "高"
        assert r1["value_outcome"] == "留存"
        assert r1["value_metric"] == "7日留存"
        assert r1["stakeholder"] == "运营"
        assert "## 备注" in r1["description"] and "备注内容" in r1["description"]

        # --- R2: verified story -> done + resolution, assignee -> owner ---
        r2 = _work_item(db, mapped[ids["r2_story"]])
        assert r2["type"] == "story"
        assert r2["status"] == "done"
        assert r2["resolution"] == "done"
        assert r2["requirement_kind"] == "solution_functional"
        assert r2["owner_id"] == ids["owner"]

        # --- R3: rejected -> closed + wont_do, epic parent kept ---
        r3 = _work_item(db, mapped[ids["r3_child"]])
        assert r3["status"] == "closed"
        assert r3["resolution"] == "wont_do"
        assert r3["parent_id"] == mapped[ids["r1_epic"]]
        assert r3["requirement_kind"] == "solution_non_functional"

        # --- R4: story parent -> re-parented to epic ancestor + related link ---
        r4 = _work_item(db, mapped[ids["r4_grandchild"]])
        assert r4["parent_id"] == mapped[ids["r1_epic"]]
        assert r4["requirement_kind"] == "solution_functional"  # legacy alias
        link = db.execute(
            "SELECT target_id FROM work_item_links WHERE source_id = ? AND link_type = 'relates_to'",
            (mapped[ids["r4_grandchild"]],),
        ).fetchone()
        assert link is not None and link["target_id"] == mapped[ids["r3_child"]]

        # --- R5: merged into linked item, only empty fields filled ---
        r5 = _work_item(db, ids["linked_target"])
        assert r5["title"] == "既有标题"  # non-empty: untouched
        assert r5["status"] == "in_progress"  # linked item keeps its state
        assert r5["priority"] == "high"
        assert "既有描述" in r5["description"]
        assert "## 原需求描述" in r5["description"] and "需求描述X" in r5["description"]
        assert r5["requirement_kind"] == "transition"

        # --- R6: stakeholder -> epic, under_review -> needs_review ---
        r6 = _work_item(db, mapped[ids["r6_stakeholder"]])
        assert r6["type"] == "epic"
        assert r6["status"] == "needs_review"

        # --- numbering + rank order (created items sort after existing) ---
        numbers = [
            _work_item(db, mapped[ids[k]])["number"]
            for k in ("r1_epic", "r2_story", "r3_child", "r4_grandchild", "r6_stakeholder")
        ]
        assert numbers == [3, 4, 5, 6, 7]
        ranks = [
            _work_item(db, mapped[ids[k]])["rank"]
            for k in ("r1_epic", "r2_story", "r3_child", "r4_grandchild", "r6_stakeholder")
        ]
        assert all(r is not None for r in ranks)
        assert ranks == sorted(ranks)
        next_number = db.execute(
            "SELECT next_work_item_number FROM projects WHERE id = ?", (ids["project"],)
        ).fetchone()["next_work_item_number"]
        assert next_number == 8

        # --- reference backfill ---
        r2_item = mapped[ids["r2_story"]]
        assert db.execute(
            "SELECT work_item_id FROM test_cases WHERE id = ?", (ids["case"],)
        ).fetchone()["work_item_id"] == r2_item
        assert db.execute(
            "SELECT work_item_id FROM test_case_drafts WHERE id = ?", (ids["draft"],)
        ).fetchone()["work_item_id"] == r2_item
        assert db.execute(
            "SELECT work_item_id FROM sprint_items WHERE id = ?", (ids["sprint_item"],)
        ).fetchone()["work_item_id"] == r2_item

    # --- idempotency: re-running the data migration is a no-op ---
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "requirement_merge_migration",
        BACKEND_ROOT / "alembic" / "versions" / f"{REVISION}_requirement_merge.py",
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        migration._migrate_requirements(conn)
        migration._backfill_references(conn)
    with sqlite3.connect(db_path) as db:
        count = db.execute(
            "SELECT COUNT(*) FROM legacy_id_map WHERE entity_type = 'requirement'"
        ).fetchone()[0]
        assert count == 6
        created = db.execute(
            "SELECT COUNT(*) FROM work_items WHERE source_summary = 'requirement_merge'"
        ).fetchone()[0]
        assert created == 5

    # --- commit 3 (20260928_0015) drops the table after coverage ---
    at_head = _alembic(db_path, "upgrade", "head")
    assert at_head.returncode == 0, at_head.stderr or at_head.stdout
    with sqlite3.connect(db_path) as db:
        tables = {
            r[0] for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert "requirements" not in tables
        assert "legacy_id_map" in tables
        # references now live only on work_item_id; issues keeps its legacy
        # column (no FK) for JR-M05
        for table in ("test_cases", "test_case_drafts", "sprint_items"):
            columns = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
            assert "requirement_id" not in columns
        assert "requirement_id" in {
            r[1] for r in db.execute("PRAGMA table_info(issues)")
        }

    # --- downgrade round-trip (head -> PARENT) ---
    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        tables = {
            r[0] for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert "legacy_id_map" not in tables
        assert "requirements" in tables
        columns = {r[1] for r in db.execute("PRAGMA table_info(work_items)")}
        assert not (set(NEW_COLUMNS) & columns)
        # 20260928_0015.downgrade() recreates the table empty on purpose;
        # data recovery is out of scope.
        assert db.execute("SELECT COUNT(*) FROM requirements").fetchone()[0] == 0

    again = _alembic(db_path, "upgrade", "head")
    assert again.returncode == 0, again.stderr or again.stdout
