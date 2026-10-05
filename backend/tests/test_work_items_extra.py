"""Extra coverage for app.work_items router/service/status: intake preview,
404/403/409/422 branches, bulk-operation error paths, team-scoped workflow
transitions, and batch authorization for non-owner project roles."""

import uuid

import httpx
import pytest

from app.ai.service import get_ai_service
from app.core.deps import get_current_user
from app.models.permission import PermissionAction, PermissionResource, RolePermission
from app.models.project import Project
from app.models.team import ProjectMember, Team
from app.models.user import User, UserRole
from app.models.work_item import WorkItem, WorkItemStatus
from app.models.workflow import WorkflowEntityType, WorkflowTransition
from app.work_items.status import WorkItemStatusNotFound, change_work_item_status


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


class _StubAI:
    def __init__(self, reply=None, error=None):
        self.reply = reply
        self.error = error

    async def clarify_work_item(self, raw_text):
        if self.error is not None:
            raise self.error
        return self.reply


@pytest.fixture
def ai_preview_override():
    def _install(stub):
        from app.main import app

        app.dependency_overrides[get_ai_service] = lambda: stub

    yield _install
    from app.main import app

    app.dependency_overrides.pop(get_ai_service, None)


@pytest.mark.asyncio
async def test_intake_preview_returns_ai_suggestion(db_session, app_client, ai_preview_override):
    ai_preview_override(_StubAI(reply={"title": "整理后的标题", "type": "task"}))
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/intake/preview", json={"raw_text": "帮我整理一下这个需求"})
    assert r.status_code == 200
    body = r.json()
    # R6-F01: no "degraded" flag exists — a suggestion is always model output.
    assert "degraded" not in body
    assert body["ai_suggestion"]["title"] == "整理后的标题"


@pytest.mark.asyncio
async def test_intake_preview_reports_explicit_error_when_ai_fails(
    db_session, app_client, ai_preview_override
):
    """R6-F01: a model failure is surfaced explicitly, not substituted by raw text."""
    ai_preview_override(_StubAI(error=RuntimeError("provider down")))
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/work-items/intake/preview", json={"raw_text": "第一行标题\n其余描述"}
        )
    assert r.status_code == 503, r.text
    body = r.json()
    assert body["code"] == "ai_upstream_unavailable"
    assert "原始输入已保留" in body["message"]
    # the raw text is NOT echoed back as a fabricated suggestion
    assert "ai_suggestion" not in body


@pytest.mark.asyncio
async def test_update_missing_work_item_is_404(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.put(f"/api/v1/work-items/{uuid.uuid4()}", json={"title": "x"})
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_update_with_invalid_status_transition_is_422(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await c.post(
            "/api/v1/work-items/", json={"title": "Done item", "project_id": pid, "status": "done"}
        )
        item_id = created.json()["id"]
        r = await c.put(f"/api/v1/work-items/{item_id}", json={"status": "in_progress"})
    assert r.status_code == 422
    assert "done" in r.json()["detail"]


@pytest.mark.asyncio
async def test_patch_status_missing_item_is_404(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.patch(
            f"/api/v1/work-items/{uuid.uuid4()}/status", json={"status": "needs_review"}
        )
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_patch_same_status_is_allowed_noop(db_session, app_client, seed_project):
    """Same-status transitions short-circuit workflow validation."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await c.post("/api/v1/work-items/", json={"title": "Same", "project_id": pid})
        body = created.json()
        r = await c.patch(
            f"/api/v1/work-items/{body['id']}/status", json={"status": body["status"]}
        )
    assert r.status_code == 200
    assert r.json()["status"] == body["status"]
    assert r.json()["revision"] == body["revision"] + 1


@pytest.mark.asyncio
async def test_bulk_update_reports_missing_items(db_session, app_client, seed_project):
    missing_id = str(uuid.uuid4())
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/work-items/bulk",
            json={"update": [{"id": missing_id, "title": "ghost"}]},
        )
    assert r.status_code == 200
    assert r.json()["errors"] == [{"id": missing_id, "error": "事项不存在"}]
    assert r.json()["updated"] == []


@pytest.mark.asyncio
async def test_bulk_update_status_conflict_and_not_found(
    db_session, app_client, seed_project, monkeypatch
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await c.post("/api/v1/work-items/", json={"title": "Bulk", "project_id": pid})
        item = created.json()

        conflict = await c.post(
            "/api/v1/work-items/bulk",
            json={
                "update": [
                    {
                        "id": item["id"],
                        "status": "needs_review",
                        "expected_revision": 999,
                    }
                ]
            },
        )
        assert conflict.status_code == 200
        assert conflict.json()["errors"] == [
            {
                "id": item["id"],
                "code": "revision_conflict",
                "error": "事项已被其他人更新，请刷新后重试",
            }
        ]

        async def _raise_not_found(db, user, work_item_id, *args, **kwargs):
            raise WorkItemStatusNotFound(work_item_id)

        monkeypatch.setattr(
            "app.work_items.commands.change_work_item_status", _raise_not_found
        )
        gone = await c.post(
            "/api/v1/work-items/bulk",
            json={"update": [{"id": item["id"], "status": "needs_review"}]},
        )
        assert gone.status_code == 200
        assert gone.json()["errors"] == [
            {"id": item["id"], "code": "not_found", "error": "事项不存在"}
        ]


@pytest.mark.asyncio
async def test_bulk_delete_reports_missing_items(db_session, app_client):
    missing_id = str(uuid.uuid4())
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/work-items/bulk", json={"delete": [{"id": missing_id}]}
        )
    assert r.status_code == 200
    assert r.json()["errors"] == [{"id": missing_id, "error": "事项不存在"}]
    assert r.json()["deleted"] == []


@pytest.mark.asyncio
async def test_children_of_missing_parent_is_404(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/work-items/{uuid.uuid4()}/children")
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_projectless_item_forbidden_for_other_users(
    db_session, app_client, seed_user
):
    other = User(
        username=f"other-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(other)
    await db_session.flush()
    item = WorkItem(title="Unscoped", reporter_id=other.id, status="needs_triage")
    db_session.add(item)
    await db_session.flush()
    await db_session.refresh(item)

    async with await _client(app_client) as c:
        forbidden = await c.get(f"/api/v1/work-items/{item.id}")

    assert forbidden.status_code == 403

    # Admins may view unscoped items of other users.
    admin = User(
        username=f"admin-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        role=UserRole.admin.value,
    )
    db_session.add(admin)
    await db_session.flush()
    from app.main import app

    app.dependency_overrides[get_current_user] = lambda: admin
    async with await _client(app_client) as c:
        allowed = await c.get(f"/api/v1/work-items/{item.id}")
    assert allowed.status_code == 200


@pytest.mark.asyncio
async def test_single_transition_uses_team_scoped_workflow(db_session, seed_user):
    """Team-scoped WorkflowTransition wins for a single status change."""
    team = Team(name="Flow Team", key=f"FT-{uuid.uuid4().hex[:6].upper()}")
    db_session.add(team)
    await db_session.flush()
    await db_session.refresh(team)
    db_session.add(
        WorkflowTransition(
            team_id=team.id,
            entity_type=WorkflowEntityType.work_item.value,
            name="团队直接完成",
            from_status=WorkItemStatus.needs_triage.value,
            to_status=WorkItemStatus.done.value,
            is_active=True,
        )
    )
    item = WorkItem(
        title="Team scoped",
        team_id=team.id,
        reporter_id=seed_user.id,
        status=WorkItemStatus.needs_triage.value,
    )
    db_session.add(item)
    await db_session.flush()
    await db_session.refresh(item)

    updated = await change_work_item_status(
        db_session, seed_user, item.id, WorkItemStatus.done.value
    )
    assert updated.status == WorkItemStatus.done.value

    # Second call hits the request-scoped transition cache.
    back = await change_work_item_status(
        db_session, seed_user, item.id, WorkItemStatus.done.value
    )
    assert back.status == WorkItemStatus.done.value


async def _setup_foreign_project_with_member(db_session, seed_user, role):
    owner = User(
        username=f"owner-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(owner)
    await db_session.flush()
    project = Project(
        name="Foreign", key=f"F{uuid.uuid4().hex[:6].upper()}", owner_id=owner.id
    )
    db_session.add(project)
    await db_session.flush()
    await db_session.refresh(project)
    db_session.add(ProjectMember(project_id=project.id, user_id=seed_user.id, role=role))
    item = WorkItem(
        title="Foreign item",
        project_id=project.id,
        reporter_id=owner.id,
        status=WorkItemStatus.needs_triage.value,
    )
    db_session.add(item)
    await db_session.flush()
    await db_session.refresh(item)
    return project, item


@pytest.mark.asyncio
async def test_bulk_status_forbidden_for_non_member(db_session, app_client, seed_user):
    _, item = await _setup_foreign_project_with_member(db_session, seed_user, role="viewer")
    # Remove membership so the user is a plain non-member.
    from sqlalchemy import delete as sql_delete

    await db_session.execute(
        sql_delete(ProjectMember).where(
            ProjectMember.project_id == item.project_id,
            ProjectMember.user_id == seed_user.id,
        )
    )

    async with await _client(app_client) as c:
        r = await c.put(
            "/api/v1/work-items/bulk/status",
            json={"ids": [str(item.id)], "status": "needs_review"},
        )
    assert r.status_code == 403
    assert r.json()["detail"] == "当前用户不是项目成员"


@pytest.mark.asyncio
async def test_bulk_status_viewer_role_denied_by_default(db_session, app_client, seed_user):
    _, item = await _setup_foreign_project_with_member(db_session, seed_user, role="viewer")
    async with await _client(app_client) as c:
        r = await c.put(
            "/api/v1/work-items/bulk/status",
            json={"ids": [str(item.id)], "status": "needs_review"},
        )
    assert r.status_code == 403
    assert r.json()["detail"] == "当前角色没有执行该操作的权限"


@pytest.mark.asyncio
async def test_bulk_status_viewer_role_allowed_by_explicit_permission(
    db_session, app_client, seed_user
):
    project, item = await _setup_foreign_project_with_member(
        db_session, seed_user, role="viewer"
    )
    db_session.add(
        RolePermission(
            project_id=project.id,
            role="viewer",
            resource=PermissionResource.work_items.value,
            action=PermissionAction.edit.value,
            allowed=True,
        )
    )
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.put(
            "/api/v1/work-items/bulk/status",
            json={"ids": [str(item.id)], "status": "needs_review"},
        )
    assert r.status_code == 200, r.text
    assert r.json()[0]["status"] == "needs_review"


@pytest.mark.asyncio
async def test_bulk_status_member_role_denied_by_explicit_permission(
    db_session, app_client, seed_user
):
    project, item = await _setup_foreign_project_with_member(
        db_session, seed_user, role="member"
    )
    db_session.add(
        RolePermission(
            project_id=project.id,
            role="member",
            resource=PermissionResource.work_items.value,
            action=PermissionAction.edit.value,
            allowed=False,
        )
    )
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.put(
            "/api/v1/work-items/bulk/status",
            json={"ids": [str(item.id)], "status": "needs_review"},
        )
    assert r.status_code == 403
    assert r.json()["detail"] == "当前角色没有执行该操作的权限"
