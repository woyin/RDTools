"""AI SDLC Orchestrator API tests."""

import httpx
import pytest
from sqlalchemy import select

from app.models.requirement import Requirement
from app.models import test_case as test_case_models
from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_ai_sdlc_preview_generates_ba_tree_value_linkage_and_tests(app_client, seed_project):
    async with await _client(app_client) as c:
        response = await c.post("/api/v1/ai-sdlc/preview", json={
            "project_id": str(seed_project.id),
            "raw_text": "提升企业客户续费率，减少客户成功团队的人工跟进成本",
        })

    assert response.status_code == 200
    body = response.json()
    assert body["project_id"] == str(seed_project.id)
    assert body["value_outcome"] == "提升企业客户续费率"
    assert body["value_metric"] == "续费率"
    assert body["stakeholder"] == "企业客户"
    assert [item["type"] for item in body["requirements"]] == [
        "business",
        "stakeholder",
        "solution_functional",
        "transition",
    ]
    assert all(item["value_outcome"] == "提升企业客户续费率" for item in body["requirements"])
    assert len(body["test_cases"]) >= 2
    assert body["test_cases"][0]["title"].startswith("验证")


@pytest.mark.asyncio
async def test_ai_sdlc_apply_persists_requirements_work_items_tests_and_value_map_tags(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        response = await c.post("/api/v1/ai-sdlc/apply", json={
            "project_id": str(seed_project.id),
            "raw_text": "提升企业客户续费率，减少客户成功团队的人工跟进成本",
        })

    assert response.status_code == 201
    body = response.json()
    assert body["created"] is True
    assert len(body["created_requirement_ids"]) == 4
    assert len(body["created_work_item_ids"]) == 4
    assert len(body["created_test_case_ids"]) >= 2

    requirement_result = await db_session.execute(
        select(Requirement).where(Requirement.project_id == seed_project.id).order_by(Requirement.sort_order)
    )
    requirements = list(requirement_result.scalars().all())
    assert [req.type for req in requirements] == ["business", "stakeholder", "solution_functional", "transition"]
    assert requirements[1].parent_id == requirements[0].id
    assert requirements[2].parent_id == requirements[1].id
    assert requirements[3].parent_id == requirements[0].id
    assert all(req.value_outcome == "提升企业客户续费率" for req in requirements)

    work_item_result = await db_session.execute(select(WorkItem).where(WorkItem.project_id == seed_project.id))
    work_items = list(work_item_result.scalars().all())
    assert len(work_items) == 4
    assert all("value:提升企业客户续费率" in (item.tags or "") for item in work_items)
    assert any("requirement_type:solution_functional" in (item.tags or "") for item in work_items)

    test_case_result = await db_session.execute(select(test_case_models.TestCase).where(test_case_models.TestCase.project_id == seed_project.id))
    test_cases = list(test_case_result.scalars().all())
    assert len(test_cases) >= 2
    assert all(tc.ai_generated for tc in test_cases)
    assert {tc.requirement_id for tc in test_cases} == {requirements[2].id}

    async with await _client(app_client) as c:
        value_map = await c.get(f"/api/v1/value-map/projects/{seed_project.id}")
    assert value_map.status_code == 200
    outcome = next(node for node in value_map.json()["nodes"] if node["type"] == "outcome")
    assert outcome["ba_type_counts"]["business"] == 1
    assert outcome["ba_type_counts"]["solution_functional"] == 1
