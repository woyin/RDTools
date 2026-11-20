"""Z2-T2: Work Item Markdown task book export (product-design §4.2).

The router is mounted on a minimal app so the export can be verified before
the route-registration task wires it into ``app/main.py``.
"""

from datetime import date
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.audit_log import AuditLog
from app.models.label import Label
from app.models.project import Project
from app.models.sprint import Sprint, SprintItem, SprintStatus
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemLink
from app.work_items.task_book_router import router as task_book_router

API_PREFIX = "/api/v1"
GOLDEN = Path(__file__).parent / "fixtures" / "task_book" / "expected.md"


@pytest_asyncio.fixture
async def client(db_session, seed_user):
    """Router-only app plus a switchable current user."""
    app = FastAPI()
    app.include_router(task_book_router, prefix=API_PREFIX)
    state = {"user": seed_user}

    async def override_db():
        yield db_session

    def override_user():
        return state["user"]

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http, state
    app.dependency_overrides.clear()


async def _user(db_session, username: str, full_name: str | None = None) -> User:
    user = User(
        username=username,
        email=f"{username}@example.test",
        full_name=full_name,
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


async def _project(db_session, key: str, owner: User, name: str) -> Project:
    project = Project(name=name, key=key, owner_id=owner.id)
    db_session.add(project)
    await db_session.flush()
    await db_session.refresh(project)
    return project


async def _item(db_session, project, number: int, title: str, reporter: User, **fields) -> WorkItem:
    item = WorkItem(
        project_id=project.id if project is not None else None,
        number=number,
        title=title,
        reporter_id=reporter.id,
        **fields,
    )
    db_session.add(item)
    await db_session.flush()
    await db_session.refresh(item)
    return item


async def _seed_scenario(db_session, seed_user):
    """Seed the fixed work item whose rendering is the golden file."""
    owner = await _user(db_session, "owner-lin", "林责")
    project = await _project(db_session, "RD", seed_user, "研发工具")
    parent = await _item(db_session, project, 6, "父事项", seed_user)
    blocker = await _item(db_session, project, 8, "被阻塞事项", seed_user)
    blocked = await _item(db_session, project, 5, "前置事项", seed_user)
    item = await _item(
        db_session,
        project,
        7,
        "任务书导出",
        seed_user,
        description="支持按 id 导出 Markdown 任务书。\n第二行原样保留：不做转义。",
        execution_constraints="仅只读；不写审计。",
        acceptance_criteria="导出正文逐字节稳定。",
        acceptance_items=[
            {"id": "a2", "text": "返回 text/markdown"},
            {"id": "a1", "text": "末尾恰好一个换行"},
        ],
        clarification_questions=[
            {"id": "q1", "question": "是否需要 by-key 导出？", "answer": None, "required": True},
            {"id": "q2", "question": "revision 冲突返回 409？", "answer": None, "required": True},
        ],
        type="requirement",
        status="ready_for_planning",
        priority="high",
        revision=3,
        owner_id=owner.id,
        parent_id=parent.id,
    )
    db_session.add_all(
        [
            Label(project_id=project.id, name="backend", name_lower="backend"),
            Label(project_id=project.id, name="验收", name_lower="验收"),
        ]
    )
    await db_session.flush()
    labels = (
        await db_session.execute(select(Label).where(Label.project_id == project.id))
    ).scalars().all()
    item.labels = list(labels)
    sprint = Sprint(
        project_id=project.id,
        name="Sprint 12",
        status=SprintStatus.active.value,
        start_date=date(2026, 1, 5),
        end_date=date(2026, 1, 16),
    )
    db_session.add(sprint)
    await db_session.flush()
    db_session.add(SprintItem(sprint_id=sprint.id, work_item_id=item.id))
    # Stored canonically: the blocker is always the source of a blocks row.
    db_session.add(WorkItemLink(source_id=item.id, target_id=blocker.id, link_type="blocks"))
    db_session.add(WorkItemLink(source_id=blocked.id, target_id=item.id, link_type="blocks"))
    await db_session.flush()
    return {"project": project, "item": item, "owner": owner}


@pytest_asyncio.fixture
async def scenario(db_session, seed_user):
    return await _seed_scenario(db_session, seed_user)


@pytest.mark.asyncio
class TestTaskBookExport:
    async def test_task_book_matches_golden_file(self, client, scenario):
        http, _ = client
        res = await http.get(f"{API_PREFIX}/work-items/{scenario['item'].id}/task-book")
        assert res.status_code == 200
        assert res.content == GOLDEN.read_bytes()

    async def test_task_book_is_byte_stable_across_two_calls(self, client, scenario):
        http, _ = client
        url = f"{API_PREFIX}/work-items/{scenario['item'].id}/task-book"
        first = await http.get(url)
        second = await http.get(url)
        assert first.status_code == 200
        assert second.status_code == 200
        assert first.content == second.content

    async def test_task_book_cross_project_dependency_exports_key_only(
        self, client, db_session, seed_user, scenario
    ):
        http, _ = client
        other_project = await _project(db_session, "XX", seed_user, "其它项目")
        # A cross-project edge cannot be created through the dependency service;
        # the export must still degrade to key only when such a row exists.
        outsider = await _item(db_session, other_project, 1, "跨项目标题不得外泄", seed_user)
        db_session.add(
            WorkItemLink(source_id=outsider.id, target_id=scenario["item"].id, link_type="blocks")
        )
        await db_session.flush()

        res = await http.get(f"{API_PREFIX}/work-items/{scenario['item'].id}/task-book")
        text = res.text
        assert res.status_code == 200
        assert "- blocked_by: XX-1\n" in text
        assert "跨项目标题不得外泄" not in text

    async def test_task_book_missing_fields_say_unknown(self, client, db_session, seed_user):
        http, _ = client
        bare = await _item(db_session, None, None, "只有标题", seed_user)
        res = await http.get(f"{API_PREFIX}/work-items/{bare.id}/task-book")
        text = res.text
        assert res.status_code == 200
        assert text.startswith("# 未知 只有标题\n\n")
        for line in (
            "- key: 未知",
            "- revision: 1",
            "- owner: 未知",
            "- sprint: 未知",
            "- parent: 未知",
            "- labels: 未知",
        ):
            assert f"{line}\n" in text
        for section in ("## 目标", "## 来源范围与约束", "## 验收标准", "## 未决问题", "## 依赖"):
            assert f"{section}\n\n未知\n" in text or text.endswith(f"{section}\n\n未知\n")
        assert "### 验收项\n\n未知\n" in text

    async def test_task_book_revision_mismatch_returns_409(self, client, scenario):
        http, _ = client
        res = await http.get(
            f"{API_PREFIX}/work-items/{scenario['item'].id}/task-book",
            params={"revision": 2},
        )
        assert res.status_code == 409
        assert res.json()["detail"] == "导出要求的版本与当前不一致，请刷新后重试"
        current = await http.get(
            f"{API_PREFIX}/work-items/{scenario['item'].id}/task-book",
            params={"revision": 3},
        )
        assert current.status_code == 200

    async def test_task_book_outsider_returns_404(self, client, db_session, scenario):
        http, state = client
        outsider = await _user(db_session, "outsider-zhou", "周外")
        state["user"] = outsider
        res = await http.get(f"{API_PREFIX}/work-items/{scenario['item'].id}/task-book")
        assert res.status_code == 404
        assert "任务书导出" not in res.text

    async def test_task_book_content_type_is_markdown_utf8(self, client, scenario):
        http, _ = client
        res = await http.get(f"{API_PREFIX}/work-items/{scenario['item'].id}/task-book")
        assert res.status_code == 200
        assert res.headers["content-type"] == "text/markdown; charset=utf-8"
        assert "任务书导出" in res.content.decode("utf-8")

    async def test_task_book_ends_with_exactly_one_newline(self, client, scenario):
        http, _ = client
        res = await http.get(f"{API_PREFIX}/work-items/{scenario['item'].id}/task-book")
        body = res.content
        assert body.endswith(b"\n")
        assert not body.endswith(b"\n\n")
        assert b"\r" not in body

    async def test_task_book_writes_no_audit_row(self, client, db_session, scenario):
        http, _ = client
        item = scenario["item"]
        before_audit = await db_session.scalar(select(func.count()).select_from(AuditLog))
        before_revision = item.revision
        res = await http.get(f"{API_PREFIX}/work-items/{item.id}/task-book")
        assert res.status_code == 200
        after_audit = await db_session.scalar(select(func.count()).select_from(AuditLog))
        await db_session.refresh(item)
        assert after_audit == before_audit == 0
        assert item.revision == before_revision
