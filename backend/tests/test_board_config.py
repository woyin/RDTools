"""JR-W01: board columns map one or more statuses; projects get a default board.

- Creating a project auto-creates 默认看板 with 待处理/进行中/待验证/完成
  covering every built-in status exactly once (HTTP + migration backfill
  for pre-existing projects).
- Multi-status columns count WIP across all their statuses and expose
  ``statuses`` in serialization.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.models.lean_kanban import KanbanBoard, KanbanColumn
from app.models.work_item import WorkItem
from app.work_items.categories import STATUS_CATEGORIES

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0012"


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def _covered_statuses(columns: list[KanbanColumn]) -> set[str]:
    covered: set[str] = set()
    for col in columns:
        covered.update(col.statuses or [col.status_key])
    return covered


# --- project creation auto-board -----------------------------------------


@pytest.mark.asyncio
async def test_creating_a_project_creates_the_default_board(client):
    response = await client.post(
        "/api/v1/projects", json={"name": "看板项目"}
    )
    assert response.status_code == 201, response.text
    project_id = response.json()["id"]

    boards = await client.get(f"/api/v1/kanban/projects/{project_id}/boards")
    if boards.status_code == 404:
        boards = await client.get("/api/v1/kanban/boards", params={"project_id": project_id})
    assert boards.status_code == 200, boards.text
    board_list = boards.json()
    assert len(board_list) == 1
    assert board_list[0]["name"] == "默认看板"

    detail = await client.get(f"/api/v1/kanban/boards/{board_list[0]['id']}")
    assert detail.status_code == 200, detail.text
    columns = detail.json()["columns"]
    assert [c["name"] for c in columns] == ["待处理", "进行中", "待验证", "完成"]
    covered: set[str] = set()
    for col in columns:
        covered.update(col["statuses"])
    assert covered == set(STATUS_CATEGORIES)
    assert sum(len(c["statuses"]) for c in columns) == len(STATUS_CATEGORIES)
    done_column = columns[-1]
    assert done_column["is_done_column"] is True
    assert done_column["statuses"] == ["closed", "done"]


# --- multi-status WIP + serialization -------------------------------------


@pytest.mark.asyncio
async def test_multi_status_column_counts_wip_across_statuses(
    db_session, seed_project
):
    from app.lean_kanban.service import column_status_keys, column_wip
    from app.lean_kanban.service import serialize_board_column

    board = KanbanBoard(project_id=seed_project.id, name="多状态")
    db_session.add(board)
    await db_session.flush()
    done_col = KanbanColumn(
        board_id=board.id, name="完成", status_key="done",
        statuses=["done", "closed"], sort_order=0, is_done_column=True,
    )
    single_col = KanbanColumn(
        board_id=board.id, name="进行中", status_key="in_progress", sort_order=1,
    )
    db_session.add_all([done_col, single_col])
    for i, status in enumerate(["done", "closed", "in_progress", "needs_triage"]):
        db_session.add(
            WorkItem(
                title=f"事项{i}", type="task", status=status, priority="medium",
                project_id=seed_project.id, reporter_id=seed_project.owner_id,
            )
        )
    await db_session.commit()
    board_id = board.id
    # Reload with eager columns (identity-map instances skip selectin loads,
    # and lazy-loading a relationship is illegal in async context).
    db_session.expire_all()
    board = (
        await db_session.execute(
            select(KanbanBoard)
            .where(KanbanBoard.id == board_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()

    items = list(
        (
            await db_session.execute(
                select(WorkItem).where(WorkItem.project_id == seed_project.id)
            )
        ).scalars()
    )

    wip = column_wip(board, items)
    assert wip["done"] == 2  # done + closed both land in 完成
    assert wip["in_progress"] == 1

    assert column_status_keys(single_col) == ("in_progress",)
    assert column_status_keys(done_col) == ("done", "closed")

    serialized = serialize_board_column(done_col, wip)
    assert serialized["statuses"] == ["done", "closed"]
    assert serialized["current_wip"] == 2
    single = serialize_board_column(single_col, wip)
    assert single["statuses"] == ["in_progress"]


@pytest.mark.asyncio
async def test_ensure_default_board_is_idempotent(db_session, seed_project):
    from app.lean_kanban.service import ensure_default_board

    first = await ensure_default_board(db_session, seed_project.id)
    assert first is not None
    second = await ensure_default_board(db_session, seed_project.id)
    assert second is None
    boards = list(
        (
            await db_session.execute(
                KanbanBoard.__table__.select().where(
                    KanbanBoard.project_id == seed_project.id
                )
            )
        ).fetchall()
    )
    assert len(boards) == 1


# --- migration backfill ----------------------------------------------------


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


def test_board_migration_backfills_default_boards(tmp_path: Path):
    db_path = tmp_path / "board-migration.db"
    prepared = _alembic(db_path, "upgrade", PARENT_REVISION)
    assert prepared.returncode == 0, prepared.stderr or prepared.stdout

    base = datetime(2026, 9, 1, tzinfo=timezone.utc)
    base_str = base.isoformat(" ")
    project_ids = [uuid.uuid4().hex, uuid.uuid4().hex]
    owner_id = uuid.uuid4().hex
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO users (id, username, email, hashed_password, is_active, role, "
            "user_kind, created_at, updated_at) VALUES (?, 'u1', 'u1@x.io', 'x', 1, "
            "'member', 'human', ?, ?)",
            (owner_id, base_str, base_str),
        )
        for i, pid in enumerate(project_ids):
            db.execute(
                "INSERT INTO projects (id, name, key, status, owner_id, created_at, updated_at) "
                "VALUES (?, ?, ?, 'active', ?, ?, ?)",
                (pid, f"项目 {i}", f"P{i}{uuid.uuid4().hex[:5].upper()}", owner_id, base_str, base_str),
            )
        db.commit()

    upgraded = _alembic(db_path, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(kanban_columns)")}
        assert "statuses" in columns
        boards = db.execute(
            "SELECT id, project_id FROM kanban_boards ORDER BY project_id"
        ).fetchall()
        assert {pid for _, pid in boards} == set(project_ids)
        covered: set[str] = set()
        col_count = 0
        for board_id, _ in boards:
            rows = db.execute(
                "SELECT statuses, is_done_column FROM kanban_columns "
                "WHERE board_id = ? ORDER BY sort_order",
                (board_id,),
            ).fetchall()
            col_count += len(rows)
            import json as _json

            for (statuses, is_done), _ in [(r, None) for r in rows]:
                covered.update(_json.loads(statuses))
                assert is_done in (0, 1)
        assert covered == set(STATUS_CATEGORIES)
        assert col_count == 2 * 4

    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(kanban_columns)")}
        assert "statuses" not in columns
        # Autonomous decision: backfilled boards survive the downgrade.
        board_count = db.execute("SELECT COUNT(*) FROM kanban_boards").fetchone()[0]
    assert board_count == len(project_ids)

    again = _alembic(db_path, "upgrade", "head")
    assert again.returncode == 0, again.stderr or again.stdout
    with sqlite3.connect(db_path) as db:
        # Idempotent: no duplicate boards after a second upgrade.
        board_count = db.execute("SELECT COUNT(*) FROM kanban_boards").fetchone()[0]
    assert board_count == len(project_ids)
