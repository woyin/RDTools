"""Business Analysis requirement flow tests."""

import httpx
import pytest
from sqlalchemy import select

from app.models.requirement import Requirement
from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_requirement_create_persists_business_analysis_fields_and_syncs_value_tags(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        response = await c.post("/api/v1/requirements/", json={
            "project_id": str(seed_project.id),
            "title": "提升采购下单转化率",
            "type": "business",
            "priority": "high",
            "business_value": "减少采购经理从选品到下单的流失",
            "value_outcome": "提升转化率",
            "value_metric": "下单转化率",
            "stakeholder": "采购经理",
            "acceptance_criteria": "下单转化率提升 5%",
        })

    assert response.status_code == 201
    body = response.json()
    assert body["type"] == "business"
    assert body["business_value"] == "减少采购经理从选品到下单的流失"
    assert body["value_outcome"] == "提升转化率"
    assert body["value_metric"] == "下单转化率"
    assert body["stakeholder"] == "采购经理"
    assert body["work_item_id"]

    work_item = await db_session.get(WorkItem, body["work_item_id"])
    assert work_item is not None
    assert "value:提升转化率" in work_item.tags
    assert "metric:下单转化率" in work_item.tags
    assert "persona:采购经理" in work_item.tags
    assert "requirement_type:business" in work_item.tags


@pytest.mark.asyncio
async def test_requirement_update_resyncs_solution_and_transition_value_tags(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        created = await c.post("/api/v1/requirements/", json={
            "project_id": str(seed_project.id),
            "title": "支付链路灰度切换",
            "type": "transition",
            "priority": "medium",
            "value_outcome": "收入保障",
            "value_metric": "支付成功率",
            "stakeholder": "运营负责人",
        })
        requirement_id = created.json()["id"]
        work_item_id = created.json()["work_item_id"]

        updated = await c.put(f"/api/v1/requirements/{requirement_id}", json={
            "type": "solution_functional",
            "value_outcome": "提升支付成功率",
            "value_metric": "支付成功率",
            "stakeholder": "财务负责人",
            "business_value": "降低支付失败造成的收入损失",
        })

    assert updated.status_code == 200
    body = updated.json()
    assert body["type"] == "solution_functional"
    assert body["value_outcome"] == "提升支付成功率"

    work_item = await db_session.get(WorkItem, work_item_id)
    assert "value:提升支付成功率" in work_item.tags
    assert "metric:支付成功率" in work_item.tags
    assert "persona:财务负责人" in work_item.tags
    assert "requirement_type:solution_functional" in work_item.tags
    assert "value:收入保障" not in work_item.tags


@pytest.mark.asyncio
async def test_value_map_enriches_nodes_with_requirement_types_and_ba_coverage(db_session, app_client, seed_project, seed_user):
    work_item = WorkItem(
        project_id=seed_project.id,
        title="客户自助退款能力",
        type="requirement",
        status="in_progress",
        priority="high",
        completion_percentage=40,
        tags="value:降低服务成本, metric:人工工单数, persona:客服主管, requirement_type:solution_functional",
        reporter_id=seed_user.id,
    )
    db_session.add(work_item)
    await db_session.flush()
    requirement = Requirement(
        project_id=seed_project.id,
        work_item_id=work_item.id,
        title="客户可自助提交退款申请",
        type="solution_functional",
        priority="high",
        reporter_id=seed_user.id,
        value_outcome="降低服务成本",
        value_metric="人工工单数",
        stakeholder="客服主管",
        business_value="减少人工客服重复处理退款请求",
    )
    db_session.add(requirement)
    await db_session.flush()

    async with await _client(app_client) as c:
        response = await c.get(f"/api/v1/value-map/projects/{seed_project.id}")

    assert response.status_code == 200
    body = response.json()
    item_node = next(node for node in body["nodes"] if node["type"] == "work_item")
    assert item_node["requirement_id"] == str(requirement.id)
    assert item_node["requirement_type"] == "solution_functional"
    outcome_node = next(node for node in body["nodes"] if node["type"] == "outcome")
    assert outcome_node["ba_type_counts"] == {"solution_functional": 1}
