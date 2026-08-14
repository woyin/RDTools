"""Extra coverage tests for app/issues/service.py.

Targets: list filter branches, update_status (workflow + automations),
triage_issue (AI call + open->triaged transition), and _generate_issue_key
when the project is missing.
"""

import uuid

import httpx
import pytest
from fastapi import HTTPException

from app.issues.schemas import IssueCreate, IssueStatusUpdate, IssueTriageRequest
from app.issues.service import IssueService
from app.models.issue import IssueStatus


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


class StubAIService:
    """Returns canned text for triage prompts."""

    async def chat(self, messages):
        return "AI 分诊结论：优先级高"


async def _create_issue(c, pid: str, **extra) -> str:
    payload = {"project_id": pid, "summary": "示例 Issue", **extra}
    r = await c.post("/api/v1/issues/", json=payload)
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.mark.asyncio
async def test_list_issues_applies_all_filters(
    db_session, app_client, seed_project, seed_user
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        matching = await _create_issue(
            c,
            pid,
            issue_type="bug",
            priority="high",
            assignee_id=str(seed_user.id),
        )
        await _create_issue(c, pid, issue_type="task", priority="low")

        r = await c.get(
            f"/api/v1/issues/?project_id={pid}&issue_type=bug&status=open"
            f"&priority=high&assignee_id={seed_user.id}"
        )
        assert r.status_code == 200
        ids = [row["id"] for row in r.json()]
        assert ids == [matching]


@pytest.mark.asyncio
async def test_update_status_via_service(db_session, seed_user, seed_project):
    service = IssueService(db_session)
    issue = await service.create_issue(
        IssueCreate(project_id=seed_project.id, summary="状态流转"),
        reporter_id=seed_user.id,
    )
    updated = await service.update_status(
        issue.id, IssueStatusUpdate(status=IssueStatus.in_progress), seed_user
    )
    assert updated.status == IssueStatus.in_progress.value


@pytest.mark.asyncio
async def test_triage_moves_open_issue_to_triaged(db_session, seed_user, seed_project):
    service = IssueService(db_session)
    issue = await service.create_issue(
        IssueCreate(project_id=seed_project.id, summary="待分诊"),
        reporter_id=seed_user.id,
    )
    triage, updated = await service.triage_issue(
        issue.id, IssueTriageRequest(), seed_user, StubAIService()
    )
    assert triage == "AI 分诊结论：优先级高"
    assert updated.ai_triage == triage
    assert updated.status == IssueStatus.triaged.value


@pytest.mark.asyncio
async def test_triage_keeps_non_open_status(db_session, seed_user, seed_project):
    service = IssueService(db_session)
    issue = await service.create_issue(
        IssueCreate(project_id=seed_project.id, summary="已处理中"),
        reporter_id=seed_user.id,
    )
    issue.status = IssueStatus.in_progress.value
    await db_session.flush()

    triage, updated = await service.triage_issue(
        issue.id, IssueTriageRequest(), seed_user, StubAIService()
    )
    assert updated.status == IssueStatus.in_progress.value
    assert updated.ai_triage == triage


@pytest.mark.asyncio
async def test_generate_issue_key_missing_project(db_session, seed_user):
    service = IssueService(db_session)
    with pytest.raises(HTTPException) as exc_info:
        await service.create_issue(
            IssueCreate(project_id=uuid.uuid4(), summary="无项目"),
            reporter_id=seed_user.id,
        )
    assert exc_info.value.status_code == 404


@pytest.mark.asyncio
async def test_issue_key_increments(db_session, seed_user, seed_project):
    service = IssueService(db_session)
    first = await service.create_issue(
        IssueCreate(project_id=seed_project.id, summary="第一个"),
        reporter_id=seed_user.id,
    )
    second = await service.create_issue(
        IssueCreate(project_id=seed_project.id, summary="第二个"),
        reporter_id=seed_user.id,
    )
    assert first.issue_key == f"{seed_project.key}-1"
    assert second.issue_key == f"{seed_project.key}-2"
