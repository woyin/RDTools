"""The JR-M05 issue-merge migration maps every issue to a work item.

Covers the task card's acceptance items: per-field mapping for every
issue type and status (plus all associations — related work item,
requirement via the JR-M08 legacy map, release, sprint, test case and
ai_triage), idempotency, historical issue-key resolution through
``GET /work-items/by-key``, and a downgrade round-trip.  The migration is
executed through the real alembic chain (PARENT_REVISION = 20260928_0015).
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

import sqlalchemy as sa

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0015"
REVISION = "20260928_0016"

NEW_COLUMNS = ("severity", "environment", "reproduction_steps")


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
    issues of every type and status the merge must understand."""

    prepared = _alembic(db_path, "upgrade", PARENT_REVISION)
    assert prepared.returncode == 0, prepared.stderr or prepared.stdout

    ids = {
        "owner": uuid.uuid4().hex,
        "project": uuid.uuid4().hex,
        "existing": uuid.uuid4().hex,
        "requirement_item": uuid.uuid4().hex,
        "legacy_requirement": uuid.uuid4().hex,
        "sprint": uuid.uuid4().hex,
        "release": uuid.uuid4().hex,
        "case": uuid.uuid4().hex,
        "i_epic": uuid.uuid4().hex,
        "i_story": uuid.uuid4().hex,
        "i_task": uuid.uuid4().hex,
        "i_bug": uuid.uuid4().hex,
        "i_incident": uuid.uuid4().hex,
        "i_improvement": uuid.uuid4().hex,
        "i_reopened": uuid.uuid4().hex,
    }
    ts = "2026-09-01 00:00:00"
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO users (id, username, email, is_active, role, created_at, updated_at) "
            "VALUES (?, '迁移员', 'issue-migrator@example.com', 1, 'owner', ?, ?)",
            (ids["owner"], ts, ts),
        )
        db.execute(
            "INSERT INTO projects (id, name, key, status, owner_id, next_work_item_number, "
            "created_at, updated_at) VALUES (?, '缺陷迁移项目', 'ISSM', 'active', ?, 3, ?, ?)",
            (ids["project"], ids["owner"], ts, ts),
        )
        # Pre-existing item — target of the related_work_item_id association.
        db.execute(
            "INSERT INTO work_items (id, project_id, number, title, type, status, priority, "
            "revision, reporter_id, created_at, updated_at) "
            "VALUES (?, ?, 1, '既有事项', 'task', 'needs_triage', 'medium', 1, ?, ?, ?)",
            (ids["existing"], ids["project"], ids["owner"], ts, ts),
        )
        # A requirement already merged by JR-M08 — target of the legacy
        # requirement_id association.
        db.execute(
            "INSERT INTO work_items (id, project_id, number, title, type, status, priority, "
            "revision, requirement_kind, reporter_id, created_at, updated_at) "
            "VALUES (?, ?, ?, '已并入需求', 'story', 'ready_for_planning', 'high', 1, "
            "'functional', ?, ?, ?)",
            (ids["requirement_item"], ids["project"], 2, ids["owner"], ts, ts),
        )
        db.execute(
            "INSERT INTO legacy_id_map (id, entity_type, legacy_id, work_item_id, "
            "created_at, updated_at) VALUES (?, 'requirement', ?, ?, ?, ?)",
            (uuid.uuid4().hex, ids["legacy_requirement"], ids["requirement_item"], ts, ts),
        )
        db.execute(
            "INSERT INTO sprints (id, project_id, name, status, created_at, updated_at) "
            "VALUES (?, ?, '迭代 1', 'active', ?, ?)",
            (ids["sprint"], ids["project"], ts, ts),
        )
        db.execute(
            "INSERT INTO releases (id, project_id, name, version, status, created_at, updated_at) "
            "VALUES (?, ?, '秋季发布', '1.0', 'planning', ?, ?)",
            (ids["release"], ids["project"], ts, ts),
        )
        db.execute(
            "INSERT INTO test_cases (id, project_id, title, priority, status, type, "
            "ai_generated, created_at, updated_at) "
            "VALUES (?, ?, '登录用例', 'medium', 'draft', 'functional', 0, ?, ?)",
            (ids["case"], ids["project"], ts, ts),
        )
        # (id, key, type, status, labels, related, requirement, sprint,
        #  release, case, ai_triage)
        issues = [
            (ids["i_epic"], "EPIC-9001", "epic", "open", "infra",
             ids["existing"], None, None, None, None, None),
            (ids["i_story"], "ISSM-9002", "story", "triaged", None,
             None, ids["legacy_requirement"], None, None, None, None),
            (ids["i_task"], "task-refactor", "task", "in_progress", "cleanup",
             None, None, None, ids["release"], None, None),
            (ids["i_bug"], "BUG-9004", "bug", "in_review", "regression",
             None, None, ids["sprint"], None, None, None),
            (ids["i_incident"], "INC-9005", "incident", "resolved", None,
             None, None, None, None, ids["case"], "优先级应提升，疑似数据丢失。"),
            (ids["i_improvement"], "IMP-9006", "improvement", "closed", "release, ai",
             None, None, None, None, None, None),
            (ids["i_reopened"], "ISSM-9007", "bug", "reopened", None,
             None, None, None, None, None, None),
        ]
        for (iid, key, itype, status, labels, related, requirement, sprint,
             release, case, triage) in issues:
            db.execute(
                "INSERT INTO issues (id, project_id, issue_key, issue_type, summary, "
                "description, status, priority, severity, labels, environment, "
                "reproduction_steps, acceptance_criteria, story_points, due_date, ai_triage, "
                "requirement_id, sprint_id, test_case_id, release_id, assignee_id, reporter_id, "
                "related_work_item_id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    iid, ids["project"], key, itype, f"问题摘要 {key}",
                    f"问题描述 {key}", status, "high", "major", labels,
                    "生产环境 / Linux", "1. 打开页面\n2. 观察异常", "AC-" + key,
                    3, "2026-10-01", triage, requirement, sprint, case, release,
                    ids["owner"], ids["owner"], related, ts, ts,
                ),
            )
        db.commit()
    return ids


def _issue_work_items(db: sqlite3.Connection) -> dict[str, str]:
    rows = db.execute(
        "SELECT legacy_id, work_item_id FROM legacy_id_map WHERE entity_type = 'issue'"
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def _work_item(db: sqlite3.Connection, work_item_id: str) -> sqlite3.Row:
    row = db.execute(
        "SELECT * FROM work_items WHERE id = ?", (work_item_id,)
    ).fetchone()
    assert row is not None, f"work item {work_item_id} missing"
    return row


def test_issue_merge_maps_every_field_and_association(tmp_path: Path):
    db_path = tmp_path / "issue-merge.db"
    ids = _seed_parent_state(db_path)

    upgraded = _alembic(db_path, "upgrade", REVISION)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout

    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row

        # --- structure ---
        columns = {r["name"] for r in db.execute("PRAGMA table_info(work_items)")}
        assert set(NEW_COLUMNS) <= columns
        mapped = _issue_work_items(db)
        assert set(mapped) == {ids[k] for k in (
            "i_epic", "i_story", "i_task", "i_bug", "i_incident",
            "i_improvement", "i_reopened",
        )}

        # --- type + status mapping (every row carries the defect fields) ---
        key_of = {
            "i_epic": "EPIC-9001", "i_story": "ISSM-9002", "i_task": "task-refactor",
            "i_bug": "BUG-9004", "i_incident": "INC-9005",
            "i_improvement": "IMP-9006", "i_reopened": "ISSM-9007",
        }
        expected = {
            "i_epic": ("epic", "needs_triage", None),
            "i_story": ("story", "ready_for_planning", None),
            "i_task": ("task", "in_progress", None),
            "i_bug": ("bug", "needs_validation", None),
            "i_incident": ("bug", "done", "done"),
            "i_improvement": ("change", "closed", None),
            "i_reopened": ("bug", "needs_triage", None),
        }
        for key, (wi_type, status, resolution) in expected.items():
            issue_key = key_of[key]
            wi = _work_item(db, mapped[ids[key]])
            assert wi["type"] == wi_type, key
            assert wi["status"] == status, key
            assert wi["resolution"] == resolution, key
            assert wi["title"] == f"问题摘要 {issue_key}", key
            assert wi["severity"] == "major", key
            assert wi["environment"] == "生产环境 / Linux", key
            assert wi["reproduction_steps"] == "1. 打开页面\n2. 观察异常", key
            assert wi["story_points"] == 3, key
            assert wi["due_date"] == "2026-10-01", key
            assert wi["acceptance_criteria"] == "AC-" + issue_key, key
            assert wi["owner_id"] == ids["owner"], key  # assignee -> owner
            assert wi["reporter_id"] == ids["owner"], key
            assert wi["source_summary"] == "issue_merge", key
            assert wi["project_id"] == ids["project"], key

        # incident folds into bug but keeps an "incident" label
        incident_label = db.execute(
            "SELECT l.name FROM work_item_labels wl JOIN labels l ON l.id = wl.label_id "
            "WHERE wl.work_item_id = ?", (mapped[ids["i_incident"]],),
        ).fetchall()
        assert {r["name"] for r in incident_label} == {"incident"}

        # improvement#6 keeps its two parsed labels
        improvement_labels = db.execute(
            "SELECT l.name FROM work_item_labels wl JOIN labels l ON l.id = wl.label_id "
            "WHERE wl.work_item_id = ?", (mapped[ids["i_improvement"]],),
        ).fetchall()
        assert {r["name"] for r in improvement_labels} == {"release", "ai"}
        # infra / cleanup / regression / release / ai / incident(auto)
        assert db.execute("SELECT COUNT(*) FROM labels").fetchone()[0] == 6
        assert db.execute("SELECT COUNT(*) FROM work_item_labels").fetchone()[0] == 6

        # --- associations ---
        related = db.execute(
            "SELECT target_id FROM work_item_links WHERE source_id = ? AND link_type = 'relates_to'",
            (mapped[ids["i_epic"]],),
        ).fetchone()
        assert related is not None and related["target_id"] == ids["existing"]

        req_link = db.execute(
            "SELECT target_id FROM work_item_links WHERE source_id = ? AND link_type = 'relates_to'",
            (mapped[ids["i_story"]],),
        ).fetchone()
        assert req_link is not None
        assert req_link["target_id"] == ids["requirement_item"]

        release_item = db.execute(
            "SELECT release_id, work_item_id, title, status, owner_id FROM release_items"
        ).fetchone()
        assert release_item["release_id"] == ids["release"]
        assert release_item["work_item_id"] == mapped[ids["i_task"]]
        assert release_item["title"] == "问题摘要 task-refactor"
        assert release_item["status"] == "planned"
        assert release_item["owner_id"] == ids["owner"]

        sprint_item = db.execute(
            "SELECT sprint_id, work_item_id, item_type, status, assignee_id FROM sprint_items"
        ).fetchone()
        assert sprint_item["sprint_id"] == ids["sprint"]
        assert sprint_item["work_item_id"] == mapped[ids["i_bug"]]
        assert sprint_item["item_type"] == "bug"
        assert sprint_item["status"] == "in_review"
        assert sprint_item["assignee_id"] == ids["owner"]

        assert db.execute(
            "SELECT work_item_id FROM test_cases WHERE id = ?", (ids["case"],)
        ).fetchone()["work_item_id"] == mapped[ids["i_incident"]]

        comment = db.execute(
            "SELECT author_id, content FROM comments WHERE entity_type = 'work_item' "
            "AND entity_id = ?", (mapped[ids["i_incident"]],),
        ).fetchone()
        assert comment is not None
        assert "优先级应提升，疑似数据丢失。" in comment["content"]
        assert "迁移自原 AI 分诊" in comment["content"]
        assert comment["author_id"] == ids["owner"]

        # --- historical keys keep resolving via aliases ---
        for key, wi_key in (
            ("EPIC-9001", "i_epic"),
            ("task-refactor", "i_task"),
            ("INC-9005", "i_incident"),
        ):
            alias = db.execute(
                "SELECT work_item_id FROM work_item_key_aliases WHERE key = ?", (key,)
            ).fetchone()
            assert alias is not None, key
            assert alias["work_item_id"] == mapped[ids[wi_key]], key

        # --- numbering persisted ---
        assert db.execute(
            "SELECT next_work_item_number FROM projects WHERE id = ?", (ids["project"],)
        ).fetchone()[0] == 10
        numbers = sorted(
            _work_item(db, wid)["number"] for wid in mapped.values()
        )
        assert numbers == [3, 4, 5, 6, 7, 8, 9]
        ranks = [_work_item(db, wid)["rank"] for wid in mapped.values()]
        assert all(r is not None for r in ranks)
        assert ranks == sorted(ranks)

    # --- idempotency: re-running the data migration is a no-op ---
    # (The by-key resolution check lives at the end of this test: ORM queries
    # need the model's full column set, which only exists at head once
    # JR-M06 added work_items.source_key in 20260928_0017.)
    spec = importlib.util.spec_from_file_location(
        "issue_merge_migration",
        BACKEND_ROOT / "alembic" / "versions" / f"{REVISION}_issue_merge.py",
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        migration._migrate_issues(conn)
    with sqlite3.connect(db_path) as db:
        assert len(_issue_work_items(db)) == 7
        assert db.execute(
            "SELECT COUNT(*) FROM work_items WHERE source_summary = 'issue_merge'"
        ).fetchone()[0] == 7
        assert db.execute("SELECT COUNT(*) FROM sprint_items").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM release_items").fetchone()[0] == 1
        assert db.execute(
            "SELECT COUNT(*) FROM comments WHERE entity_type = 'work_item'"
        ).fetchone()[0] == 1

    # --- downgrade round-trip (REVISION -> PARENT) ---
    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {r[1] for r in db.execute("PRAGMA table_info(work_items)")}
        assert not (set(NEW_COLUMNS) & columns)
        assert len(_issue_work_items(db)) == 0
        assert db.execute(
            "SELECT COUNT(*) FROM work_items WHERE source_summary = 'issue_merge'"
        ).fetchone()[0] == 0
        # satellites removed, issues kept intact
        assert db.execute("SELECT COUNT(*) FROM sprint_items").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM release_items").fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM comments WHERE entity_type = 'work_item'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM work_item_key_aliases"
        ).fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM issues").fetchone()[0] == 7
        assert db.execute(
            "SELECT work_item_id FROM test_cases WHERE id = ?", (ids["case"],)
        ).fetchone()[0] is None
        # the pre-existing items survive the rollback
        assert db.execute(
            "SELECT COUNT(*) FROM work_items WHERE id IN (?, ?)",
            (ids["existing"], ids["requirement_item"]),
        ).fetchone()[0] == 2

    again = _alembic(db_path, "upgrade", "head")
    assert again.returncode == 0, again.stderr or again.stdout

    # --- the original issue_key still resolves through by-key at head ---
    # (ORM queries require the model's full column set, so this check must
    # run against the head schema — JR-M06's 20260928_0017 adds the final
    # work_items column, source_key.)
    sys.path.insert(0, str(BACKEND_ROOT))
    from app.work_items.keys import resolve_work_item_key  # noqa: E402

    async def _resolve(key: str) -> str | None:
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
        maker = async_sessionmaker(engine, expire_on_commit=False)
        async with maker() as session:
            item = await resolve_work_item_key(session, key)
            await engine.dispose()
            return str(item.id) if item is not None else None

    def _hex(value: str | None) -> str | None:
        # ORM GUIDs come back hyphenated; the raw DB rows are stored as hex.
        return value.replace("-", "") if value else None

    # The downgrade -> re-upgrade cycle re-merged the issues, so the merged
    # rows carry fresh ids: read the current legacy map instead of `mapped`.
    with sqlite3.connect(db_path) as db:
        fresh_map = {
            row[0]: row[1]
            for row in db.execute(
                "SELECT legacy_id, work_item_id FROM legacy_id_map "
                "WHERE entity_type = 'issue'"
            )
        }

    assert _hex(asyncio.run(_resolve("ISSM-9007"))) == fresh_map[ids["i_reopened"]]
    assert _hex(asyncio.run(_resolve("task-refactor"))) == fresh_map[ids["i_task"]]
