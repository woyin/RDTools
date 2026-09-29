"""Extra coverage for app.traceability.router: project 404, issue and
run-result rollups in the matrix, and the AI gap-analysis endpoint."""

import uuid

import httpx
import pytest

from app.ai.service import get_ai_service
from app.models.test_case import TestCase as CaseModel
from app.models.work_item import WorkItem, WorkItemLink
from app.models.test_run import TestRun as RunModel
from app.models.test_run import TestRunResult as RunResultModel
from app.models.user import UserRole


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_matrix_missing_project_is_404_for_admin(db_session, app_client, seed_user):
    seed_user.role = UserRole.admin.value
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/traceability/projects/{uuid.uuid4()}/requirements")
    assert r.status_code == 404
    assert r.json()["detail"] == "项目不存在"


@pytest.mark.asyncio
async def test_matrix_rolls_up_issues_and_failed_results(
    db_session, app_client, seed_project, seed_user
):
    # JR-M08: requirements are requirement-kind work items.
    requirement = WorkItem(
        project_id=seed_project.id,
        title="Covered requirement",
        description="desc",
        type="story",
        requirement_kind="functional",
        status="ready_for_planning",
        priority="high",
        reporter_id=seed_user.id,
        revision=1,
    )
    db_session.add(requirement)
    await db_session.flush()
    await db_session.refresh(requirement)

    case = CaseModel(
        project_id=seed_project.id,
        work_item_id=requirement.id,
        title="Case one",
        status="draft",
    )
    db_session.add(case)
    run = RunModel(project_id=seed_project.id, name="Nightly")
    db_session.add(run)
    await db_session.flush()
    await db_session.refresh(case)
    await db_session.refresh(run)

    db_session.add(
        RunResultModel(run_id=run.id, test_case_id=case.id, status="failed")
    )
    # JR-M06: the defect is a bug-type work item linked to the requirement
    # via a relates_to WorkItemLink (issue.requirement_id became this link
    # in the JR-M05 merge).
    defect = WorkItem(
        project_id=seed_project.id,
        type="bug",
        title="Linked defect",
        status="needs_triage",
        reporter_id=seed_user.id,
    )
    db_session.add(defect)
    await db_session.flush()
    db_session.add(
        WorkItemLink(
            source_id=defect.id,
            target_id=requirement.id,
            link_type="relates_to",
        )
    )
    await db_session.flush()

    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/traceability/projects/{seed_project.id}/requirements")

    assert r.status_code == 200, r.text
    rows = r.json()["requirements"]
    assert len(rows) == 1
    row = rows[0]
    assert row["test_case_count"] == 1
    assert row["issue_count"] == 1
    assert row["test_result_count"] == 1
    assert row["failed_or_blocked_results"] == 1
    assert row["coverage_status"] == "at_risk"


class _StubAI:
    async def chat(self, messages):
        return "缺口分析：需求A未覆盖。"


@pytest.mark.asyncio
async def test_ai_gap_analysis_returns_analysis(db_session, app_client, seed_project, seed_user):
    db_session.add(
        WorkItem(
            project_id=seed_project.id,
            title="Gap requirement",
            type="story",
            requirement_kind="functional",
            reporter_id=seed_user.id,
            revision=1,
        )
    )
    await db_session.flush()

    from app.main import app

    app.dependency_overrides[get_ai_service] = lambda: _StubAI()
    try:
        async with await _client(app_client) as c:
            r = await c.post(
                f"/api/v1/traceability/projects/{seed_project.id}/ai-gap-analysis"
            )
    finally:
        app.dependency_overrides.pop(get_ai_service, None)

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["analysis"] == "缺口分析：需求A未覆盖。"
    assert body["project_id"] == str(seed_project.id)
    assert len(body["requirements"]) == 1
