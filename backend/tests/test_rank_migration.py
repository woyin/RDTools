"""The JR-M04 rank migration backfills existing backlog order and round-trips."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.work_items.ranking import backfill_rank_at

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0011"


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


def _seed_parent_state(db_path: Path) -> list[tuple[str, str]]:
    """Build the parent schema through the real migration chain, then insert
    two projects of unranked work items whose created_at order the
    backfill must preserve."""

    prepared = _alembic(db_path, "upgrade", PARENT_REVISION)
    assert prepared.returncode == 0, prepared.stderr or prepared.stdout
    base = datetime(2026, 9, 1, tzinfo=timezone.utc)
    project_ids = [uuid.uuid4().hex, uuid.uuid4().hex]
    owner_id = uuid.uuid4().hex
    items: list[tuple[str, str]] = []
    with sqlite3.connect(db_path) as db:
        for i, pid in enumerate(project_ids):
            db.execute(
                "INSERT INTO projects (id, name, key, status, owner_id, created_at, updated_at) "
                "VALUES (?, ?, ?, 'active', ?, ?, ?)",
                (pid, f"项目 {i}", f"P{i}{uuid.uuid4().hex[:5].upper()}", owner_id,
                 base.isoformat(), base.isoformat()),
            )
        # Insert interleaved across projects with deliberately unsorted
        # created_at values; the backfill must order per project.
        plan = [
            (project_ids[0], "甲", 2),
            (project_ids[1], "一", 1),
            (project_ids[0], "乙", 0),
            (project_ids[1], "二", 3),
            (project_ids[0], "丙", 1),
            (project_ids[1], "三", 2),
        ]
        for n, (pid, title, order) in enumerate(plan):
            item_id = uuid.uuid4().hex
            created = base + timedelta(days=order)
            db.execute(
                "INSERT INTO work_items (id, title, type, status, priority, "
                "project_id, reporter_id, number, created_at, updated_at) "
                "VALUES (?, ?, 'task', 'needs_triage', 'medium', ?, ?, ?, ?, ?)",
                (item_id, title, pid, owner_id, n + 1, created.isoformat(" "),
                 created.isoformat(" ")),
            )
            items.append((item_id, title))
        db.commit()
    return items


def test_rank_migration_backfills_by_created_at_and_round_trips(tmp_path: Path):
    db_path = tmp_path / "rank-migration.db"
    items = _seed_parent_state(db_path)

    upgraded = _alembic(db_path, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(work_items)")}
        assert "rank" in columns
        indexes = {row[1] for row in db.execute("PRAGMA index_list(work_items)")}
        assert "ix_work_items_project_rank" in indexes
        rows = db.execute(
            "SELECT id, title, rank FROM work_items ORDER BY project_id, rank"
        ).fetchall()
    ranks_by_item = {item_id: rank for item_id, _, rank in rows}

    # Items created earlier get smaller ranks, within each project.
    order_titles = [title for _, title, _ in rows]
    assert sorted(order_titles) == sorted(
        ["乙", "丙", "甲", "一", "三", "二"]
    )
    # Per-project backfill order follows created_at, not insertion order.
    titles_by_project: dict[str, list[str]] = {}
    with sqlite3.connect(db_path) as db:
        grouped = db.execute(
            "SELECT project_id, title, rank FROM work_items "
            "ORDER BY project_id, rank"
        ).fetchall()
    for pid, title, _rank in grouped:
        titles_by_project.setdefault(pid, []).append(title)
    assert {tuple(v) for v in titles_by_project.values()} == {
        ("乙", "丙", "甲"),
        ("一", "三", "二"),
    }
    for item_id, _ in items:
        assert ranks_by_item[item_id], f"{item_id} was not backfilled"
    # The backfill widths are the canonical fixed-width form.
    project_0_ranks = [rank for _, title, rank in rows if title in {"乙", "丙", "甲"}]
    assert project_0_ranks == [backfill_rank_at(i) for i in range(3)]

    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(work_items)")}
        assert "rank" not in columns
        indexes = {row[1] for row in db.execute("PRAGMA index_list(work_items)")}
        assert "ix_work_items_project_rank" not in indexes
        remaining = db.execute("SELECT COUNT(*) FROM work_items").fetchone()[0]
    assert remaining == len(items)

    again = _alembic(db_path, "upgrade", "head")
    assert again.returncode == 0, again.stderr or again.stdout
    with sqlite3.connect(db_path) as db:
        backfilled = db.execute(
            "SELECT COUNT(*) FROM work_items WHERE rank IS NOT NULL"
        ).fetchone()[0]
    assert backfilled == len(items)
