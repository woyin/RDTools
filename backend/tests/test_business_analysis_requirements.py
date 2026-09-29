"""Business Analysis fields on requirement work items (JR-M08 merged contract).

The old /requirements CRUD is retired (410); BA fields live directly on work
items as columns (requirement_kind + business/value fields), and the value map
reads them from the item itself.
"""

import httpx
import pytest

from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_requirement_work_item_persists_business_analysis_fields(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        response = await c.post("/api/v1/work-items", json={
            "project_id": str(seed_project.id),
            "title": "提升采购下单转化率",
            "type": "epic",
            "priority": "high",
            "requirement_kind": "business",
            "business_value": "减少采购经理从选品到下单的流失",
            "value_outcome": "提升转化率",
            "value_metric": "下单转化率",
            "stakeholder": "采购经理",
            "acceptance_criteria": "下单转化率提升 5%",
        })

    assert response.status_code in (200, 201), response.text
    body = response.json()
    assert body["requirement_kind"] == "business"
    assert body["business_value"] == "减少采购经理从选品到下单的流失"
    assert body["value_outcome"] == "提升转化率"
    assert body["value_metric"] == "下单转化率"
    assert body["stakeholder"] == "采购经理"


@pytest.mark.asyncio
async def test_requirement_work_item_update_resyncs_value_fields(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        created = await c.post("/api/v1/work-items", json={
            "project_id": str(seed_project.id),
            "title": "支付链路灰度切换",
            "type": "story",
            "requirement_kind": "transition",
            "value_outcome": "收入保障",
            "value_metric": "支付成功率",
            "stakeholder": "运营负责人",
        })
        item_id = created.json()["id"]

        updated = await c.put(f"/api/v1/work-items/{item_id}", json={
            "requirement_kind": "solution_functional",
            "value_outcome": "提升支付成功率",
            "value_metric": "支付成功率",
            "stakeholder": "财务负责人",
            "business_value": "降低支付失败造成的收入损失",
        })

    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["requirement_kind"] == "solution_functional"
    assert body["value_outcome"] == "提升支付成功率"
    assert body["stakeholder"] == "财务负责人"

    work_item = await db_session.get(WorkItem, item_id)
    assert work_item.business_value == "降低支付失败造成的收入损失"
    assert work_item.value_outcome == "提升支付成功率"


@pytest.mark.asyncio
async def test_value_map_enriches_nodes_with_requirement_types_and_ba_coverage(db_session, app_client, seed_project, seed_user):
    work_item = WorkItem(
        project_id=seed_project.id,
        title="客户自助退款能力",
        type="story",
        status="in_progress",
        priority="high",
        completion_percentage=40,
        requirement_kind="solution_functional",
        value_outcome="降低服务成本",
        value_metric="人工工单数",
        stakeholder="客服主管",
        business_value="减少人工客服重复处理退款请求",
        tags="value:降低服务成本, metric:人工工单数, persona:客服主管, requirement_type:solution_functional",
        reporter_id=seed_user.id,
    )
    db_session.add(work_item)
    await db_session.flush()

    async with await _client(app_client) as c:
        response = await c.get(f"/api/v1/value-map/projects/{seed_project.id}")

    assert response.status_code == 200
    body = response.json()
    item_node = next(node for node in body["nodes"] if node["type"] == "work_item")
    assert item_node["requirement_id"] == str(work_item.id)
    assert item_node["requirement_type"] == "solution_functional"
    outcome_node = next(node for node in body["nodes"] if node["type"] == "outcome")
    assert outcome_node["ba_type_counts"] == {"solution_functional": 1}
