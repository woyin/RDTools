"""The labels migration backfills tags into project labels (JR-M03).

Legacy ``work_items.tags`` free text is split on comma / semicolon / CJK
comma / newline, trimmed, deduplicated case-insensitively, and stored as
project-scoped labels. Managed structured tags (``key:value``) stay in the
``tags`` column and are not migrated. A database at the parent revision
already contains real ``projects``/``work_items`` tables, so only the
migration chain can represent the backfill faithfully.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "20260928_0010"
REVISION = "20260928_0011"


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


def _seed_parent_state(db_path: Path) -> tuple[str, dict[str, str]]:
    """Insert tag variants at the parent revision; return (project_id, ids)."""

    prepared = _alembic(db_path, "upgrade", PARENT_REVISION)
    assert prepared.returncode == 0, prepared.stderr or prepared.stdout

    user_id = uuid.uuid4().hex
    project_id = uuid.uuid4().hex
    base = datetime(2026, 1, 1, 12, 0, 0)
    ids: dict[str, str] = {}
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO users (id, username, email, is_active, role) "
            "VALUES (?, ?, ?, 1, 'member')",
            (user_id, f"u-{user_id[:8]}", f"{user_id[:8]}@example.test"),
        )
        db.execute(
            "INSERT INTO projects (id, name, key, status, owner_id, created_at, updated_at) "
            "VALUES (?, ?, ?, 'active', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (project_id, "Project TAGS", "TAGS", user_id),
        )
        rows = [
            # 逗号分隔 + 空格
            ("comma-space", "支付, 登录,  性能"),
            # 中文逗号 / 分号
            ("cjk", "支付；性能，安全"),
            # 大小写重复（首个大小写胜出）
            ("dup-case", "API, api, Api"),
            # 托管结构化标签（key:value）不迁移；换行分隔的普通标签迁移
            ("managed", "requirement_type:功能\n重要"),
            # 无 tags：不受影响
            ("no-tags", None),
        ]
        for suffix, tags in rows:
            item_id = uuid.uuid4().hex
            ids[suffix] = item_id
            db.execute(
                "INSERT INTO work_items (id, title, type, status, priority, "
                "project_id, reporter_id, created_at, updated_at, tags) "
                "VALUES (?, ?, 'task', 'needs_triage', 'medium', ?, ?, ?, ?, ?)",
                (
                    item_id,
                    f"tags-{suffix}",
                    project_id,
                    user_id,
                    base.isoformat(" "),
                    base.isoformat(" "),
                    tags,
                ),
            )
        db.commit()
    return project_id, ids


def test_tags_backfill_creates_labels_without_loss(tmp_path) -> None:
    db_path = tmp_path / "labels-migration.db"
    project_id, ids = _seed_parent_state(db_path)

    upgraded = _alembic(db_path, "upgrade", REVISION)
    assert upgraded.returncode == 0, upgraded.stderr or upgraded.stdout
    assert "[work-item-labels] tags 迁移完成" in upgraded.stdout

    with sqlite3.connect(db_path) as db:
        labels = dict(
            db.execute("SELECT name_lower, name FROM labels WHERE project_id = ?", (project_id,)).fetchall()
        )
        # 逗号/空格 + 中文分隔 + 大小写去重，全部普通标签到达，无丢失。
        assert labels == {
            "支付": "支付",
            "登录": "登录",
            "性能": "性能",
            "安全": "安全",
            "api": "API",
            "重要": "重要",
        }
        # 托管结构化标签留在 tags 列，未迁移。
        managed = db.execute(
            "SELECT tags FROM work_items WHERE id = ?", (ids["managed"],)
        ).fetchone()[0]
        assert "requirement_type:功能" in managed

        links = dict(
            db.execute(
                "SELECT wi.id, l.name_lower FROM work_item_labels wil "
                "JOIN labels l ON l.id = wil.label_id "
                "JOIN work_items wi ON wi.id = wil.work_item_id "
                "WHERE wi.project_id = ?",
                (project_id,),
            ).fetchall()
        )
        assert set(links[ids["comma-space"]].split(", ")) == {"支付", "登录", "性能"} or set(
            db.execute(
                "SELECT l.name_lower FROM work_item_labels wil "
                "JOIN labels l ON l.id = wil.label_id WHERE wil.work_item_id = ?",
                (ids["comma-space"],),
            ).fetchall()
        ) == {("支付",), ("登录",), ("性能",)}
        assert {
            (row[0],)
            for row in db.execute(
                "SELECT l.name_lower FROM work_item_labels wil "
                "JOIN labels l ON l.id = wil.label_id WHERE wil.work_item_id = ?",
                (ids["dup-case"],),
            ).fetchall()
        } == {("api",)}
        # 无 tags 的事项没有任何标签关联。
        assert (
            db.execute(
                "SELECT COUNT(*) FROM work_item_labels WHERE work_item_id = ?",
                (ids["no-tags"],),
            ).fetchone()[0]
            == 0
        )
        # tags 列未删除（回滚方案依赖）。
        columns = {
            row[1] for row in db.execute("PRAGMA table_info(work_items)").fetchall()
        }
        assert "tags" in columns
        assert "story_points" in columns
        assert "resolution" in columns

    # Downgrade removes the new columns and tables; tags stay restorable.
    downgraded = _alembic(db_path, "downgrade", PARENT_REVISION)
    assert downgraded.returncode == 0, downgraded.stderr or downgraded.stdout
    with sqlite3.connect(db_path) as db:
        columns = {
            row[1] for row in db.execute("PRAGMA table_info(work_items)").fetchall()
        }
        assert {"story_points", "resolution"}.isdisjoint(columns)
        tables = {
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {"labels", "work_item_labels"}.isdisjoint(tables)
        assert db.execute(
            "SELECT tags FROM work_items WHERE id = ?", (ids["managed"],)
        ).fetchone()[0]

    # Re-upgrade works (idempotent chain).
    again = _alembic(db_path, "upgrade", REVISION)
    assert again.returncode == 0, again.stderr or again.stdout
