"""Value realization map API tests."""

import httpx
import pytest

from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_value_map_groups_work_items_by_value_outcome(db_session, app_client, seed_project):
    """Map should expose outcome nodes linked to work-item nodes with delivery stages."""
    outcome_item = WorkItem(
        title="移动端下单体验优化",
        project_id=seed_project.id,
        type="requirement",
        status="done",
        priority="high",
        completion_percentage=100,
        tags="value:提升转化率, persona:采购经理, metric:下单转化率",
    )
    validation_item = WorkItem(
        title="转化率埋点校验",
        project_id=seed_project.id,
        type="task",
        status="needs_validation",
        priority="medium",
        completion_percentage=70,
        tags="value:提升转化率, metric:下单转化率",
    )
    other_item = WorkItem(
        title="内部脚本整理",
        project_id=seed_project.id,
        type="task",
        status="needs_triage",
        priority="low",
        completion_percentage=0,
    )
    db_session.add_all([outcome_item, validation_item, other_item])
    await db_session.flush()

    async with await _client(app_client) as c:
        response = await c.get(f"/api/v1/value-map/projects/{seed_project.id}")

    assert response.status_code == 200
    body = response.json()
    assert body["project_id"] == str(seed_project.id)
    assert body["summary"]["total_items"] == 3
    assert body["summary"]["realized_items"] == 1
    assert body["summary"]["validation_items"] == 1

    outcome_nodes = [node for node in body["nodes"] if node["type"] == "outcome"]
    assert {node["title"] for node in outcome_nodes} == {"提升转化率", "未归类价值目标"}

    item_nodes = [node for node in body["nodes"] if node["type"] == "work_item"]
    stages_by_title = {node["title"]: node["stage"] for node in item_nodes}
    assert stages_by_title["移动端下单体验优化"] == "realized"
    assert stages_by_title["转化率埋点校验"] == "validate"
    assert stages_by_title["内部脚本整理"] == "discover"

    conversion_outcome = next(node for node in outcome_nodes if node["title"] == "提升转化率")
    linked_targets = {link["target"] for link in body["links"] if link["source"] == conversion_outcome["id"]}
    conversion_items = {node["id"] for node in item_nodes if node["outcome"] == "提升转化率"}
    assert linked_targets == conversion_items


@pytest.mark.asyncio
async def test_value_map_supports_outcome_filter_and_risk_summary(db_session, app_client, seed_project):
    risky_item = WorkItem(
        title="支付失败率告警",
        project_id=seed_project.id,
        type="bug",
        status="in_progress",
        priority="critical",
        completion_percentage=30,
        risk="影响收入确认",
        tags="value:收入保障, metric:支付成功率",
    )
    ignored_item = WorkItem(
        title="客服知识库整理",
        project_id=seed_project.id,
        type="task",
        status="done",
        priority="low",
        completion_percentage=100,
        tags="value:降低服务成本",
    )
    db_session.add_all([risky_item, ignored_item])
    await db_session.flush()

    async with await _client(app_client) as c:
        response = await c.get(
            f"/api/v1/value-map/projects/{seed_project.id}",
            params={"outcome": "收入保障"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["summary"]["total_items"] == 1
    assert body["summary"]["at_risk_items"] == 1
    assert body["available_outcomes"] == ["收入保障", "降低服务成本"]
    assert {node["title"] for node in body["nodes"] if node["type"] == "work_item"} == {"支付失败率告警"}
    assert body["nodes"][0]["outcome"] == "收入保障"
