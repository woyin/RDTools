"""AI SDLC Orchestrator API tests."""

import httpx
import pytest
from sqlalchemy import select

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

    # JR-M08: the plan creates requirement-kind work items; "requirement" ids
    # in the response are those work item ids.
    assert set(body["created_requirement_ids"]) == set(body["created_work_item_ids"])
    work_item_result = await db_session.execute(
        select(WorkItem).where(WorkItem.project_id == seed_project.id).order_by(WorkItem.created_at)
    )
    requirements = list(work_item_result.scalars().all())
    assert len(requirements) == 4
    assert [req.requirement_kind for req in requirements] == [
        "business", "stakeholder", "solution_functional", "transition",
    ]
    assert requirements[1].parent_id == requirements[0].id
    assert requirements[2].parent_id == requirements[1].id
    assert requirements[3].parent_id == requirements[0].id
    assert all(req.value_outcome == "提升企业客户续费率" for req in requirements)
    assert all(req.source_summary == "ai_sdlc_orchestrator" for req in requirements)

    assert all("value:提升企业客户续费率" in (item.tags or "") for item in requirements)
    assert any("requirement_type:solution_functional" in (item.tags or "") for item in requirements)

    test_case_result = await db_session.execute(select(test_case_models.TestCase).where(test_case_models.TestCase.project_id == seed_project.id))
    test_cases = list(test_case_result.scalars().all())
    assert len(test_cases) >= 2
    assert all(tc.ai_generated for tc in test_cases)
    assert {tc.work_item_id for tc in test_cases} == {requirements[2].id}
    assert all(tc.requirement_id is None for tc in test_cases)

    async with await _client(app_client) as c:
        value_map = await c.get(f"/api/v1/value-map/projects/{seed_project.id}")
    assert value_map.status_code == 200
    outcome = next(node for node in value_map.json()["nodes"] if node["type"] == "outcome")
    assert outcome["ba_type_counts"]["business"] == 1
    assert outcome["ba_type_counts"]["solution_functional"] == 1


# ---------------------------------------------------------------------------
# D14: Persistent SDLC draft tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ai_sdlc_preview_with_persist_creates_persistent_draft(app_client, seed_project):
    """D14: preview with persist=true creates a persistent AIDraft record."""
    async with await _client(app_client) as c:
        response = await c.post(
            "/api/v1/ai-sdlc/preview?persist=true",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "提升研发团队发布成功率，减少线上缺陷",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["draft_id"] is not None
    assert body["revision"] == 1
    assert body["generation_mode"] == "deterministic_template"


@pytest.mark.asyncio
async def test_create_and_get_persistent_sdlc_draft(app_client, seed_project):
    """D14: create persistent draft with stable item IDs and read it back."""
    async with await _client(app_client) as c:
        create_res = await c.post(
            "/api/v1/ai-sdlc/drafts",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "提升移动端转化率，优化注册与首单结算路径",
            },
        )
        assert create_res.status_code == 201
        created = create_res.json()
        draft_id = created["draft_id"]
        assert created["revision"] == 1
        assert created["status"] == "pending"
        assert created["generation_mode"] == "deterministic_template"
        assert len(created["requirements"]) == 4
        # Verify stable item IDs
        assert created["requirements"][0]["item_id"] == "req-1"
        assert created["requirements"][1]["parent_item_id"] == "req-1"
        assert created["test_cases"][0]["requirement_item_id"] == "req-3"

        # Read back
        get_res = await c.get(f"/api/v1/ai-sdlc/drafts/{draft_id}")
        assert get_res.status_code == 200
        fetched = get_res.json()
        assert fetched["draft_id"] == draft_id
        assert fetched["raw_text"] == "提升移动端转化率，优化注册与首单结算路径"
        assert fetched["requirements"] == created["requirements"]


@pytest.mark.asyncio
async def test_different_inputs_produce_distinct_drafts_without_overwrite(app_client, seed_project):
    """D14: Different inputs create distinct drafts and do not overwrite each other."""
    async with await _client(app_client) as c:
        res1 = await c.post(
            "/api/v1/ai-sdlc/drafts",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "功能需求 A: 增加多因素认证",
            },
        )
        res2 = await c.post(
            "/api/v1/ai-sdlc/drafts",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "功能需求 B: 支持微信扫码登录",
            },
        )

    assert res1.status_code == 201
    assert res2.status_code == 201
    d1 = res1.json()
    d2 = res2.json()
    assert d1["draft_id"] != d2["draft_id"]
    assert d1["raw_text"] != d2["raw_text"]


@pytest.mark.asyncio
async def test_update_sdlc_draft_persists_edits_and_increments_revision(app_client, seed_project):
    """D14: Updating draft fields persists human edits and increments revision."""
    async with await _client(app_client) as c:
        create_res = await c.post(
            "/api/v1/ai-sdlc/drafts",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "提高客服回复效率，建立自动工单分流",
            },
        )
        draft = create_res.json()
        draft_id = draft["draft_id"]

        # Edit requirement title
        reqs = draft["requirements"]
        reqs[0]["title"] = "人工修订：客服业务目标 2.0"
        tcs = draft["test_cases"]

        update_res = await c.put(
            f"/api/v1/ai-sdlc/drafts/{draft_id}",
            json={
                "expected_revision": 1,
                "requirements": reqs,
                "test_cases": tcs,
                "value_outcome": "客服效率大幅提升",
            },
        )
        assert update_res.status_code == 200
        updated = update_res.json()
        assert updated["revision"] == 2
        assert updated["requirements"][0]["title"] == "人工修订：客服业务目标 2.0"
        assert updated["value_outcome"] == "客服效率大幅提升"

        # Read back to ensure persistence
        get_res = await c.get(f"/api/v1/ai-sdlc/drafts/{draft_id}")
        assert get_res.status_code == 200
        assert get_res.json()["revision"] == 2
        assert get_res.json()["requirements"][0]["title"] == "人工修订：客服业务目标 2.0"


@pytest.mark.asyncio
async def test_update_sdlc_draft_rejects_stale_revision(app_client, seed_project):
    """D14: Stale revision in update results in 409 Conflict."""
    async with await _client(app_client) as c:
        create_res = await c.post(
            "/api/v1/ai-sdlc/drafts",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "支持自动化测试报告导出",
            },
        )
        draft = create_res.json()
        draft_id = draft["draft_id"]

        update_res = await c.put(
            f"/api/v1/ai-sdlc/drafts/{draft_id}",
            json={
                "expected_revision": 99,  # Stale!
                "requirements": draft["requirements"],
                "test_cases": draft["test_cases"],
            },
        )
        assert update_res.status_code == 409
        assert "版本冲突" in update_res.json()["detail"]


@pytest.mark.asyncio
async def test_update_sdlc_draft_rejects_cycles(app_client, seed_project):
    """D14: Cycle in parent-child hierarchy is rejected with 422."""
    async with await _client(app_client) as c:
        create_res = await c.post(
            "/api/v1/ai-sdlc/drafts",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "提升报表性能",
            },
        )
        draft = create_res.json()
        draft_id = draft["draft_id"]

        reqs = draft["requirements"]
        # Introduce cycle: req-1 -> req-2 -> req-1
        reqs[0]["parent_item_id"] = "req-2"
        reqs[1]["parent_item_id"] = "req-1"

        update_res = await c.put(
            f"/api/v1/ai-sdlc/drafts/{draft_id}",
            json={
                "expected_revision": 1,
                "requirements": reqs,
                "test_cases": draft["test_cases"],
            },
        )
        assert update_res.status_code == 422
        assert "循环依赖" in update_res.json()["detail"]


@pytest.mark.asyncio
async def test_update_sdlc_draft_rejects_dangling_references(app_client, seed_project):
    """D14: Dangling parent or test case references are rejected with 422."""
    async with await _client(app_client) as c:
        create_res = await c.post(
            "/api/v1/ai-sdlc/drafts",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "安全审计日志导出",
            },
        )
        draft = create_res.json()
        draft_id = draft["draft_id"]

        # Dangling requirement parent
        reqs = list(draft["requirements"])
        reqs[0]["parent_item_id"] = "non-existent-req-999"

        update_res = await c.put(
            f"/api/v1/ai-sdlc/drafts/{draft_id}",
            json={
                "expected_revision": 1,
                "requirements": reqs,
                "test_cases": draft["test_cases"],
            },
        )
        assert update_res.status_code == 422
        assert "不存在的父需求" in update_res.json()["detail"]

        # Dangling test case requirement
        reqs[0]["parent_item_id"] = None
        tcs = list(draft["test_cases"])
        tcs[0]["requirement_item_id"] = "non-existent-req-888"

        update_res2 = await c.put(
            f"/api/v1/ai-sdlc/drafts/{draft_id}",
            json={
                "expected_revision": 1,
                "requirements": reqs,
                "test_cases": tcs,
            },
        )
        assert update_res2.status_code == 422
        assert "不存在的需求" in update_res2.json()["detail"]


@pytest.mark.asyncio
async def test_update_sdlc_draft_rejects_invalid_types(app_client, seed_project):
    """D14: Invalid requirement or test case types are rejected with 422."""
    async with await _client(app_client) as c:
        create_res = await c.post(
            "/api/v1/ai-sdlc/drafts",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "系统设置重构",
            },
        )
        draft = create_res.json()
        draft_id = draft["draft_id"]

        reqs = list(draft["requirements"])
        reqs[0]["type"] = "invalid_req_type"

        update_res = await c.put(
            f"/api/v1/ai-sdlc/drafts/{draft_id}",
            json={
                "expected_revision": 1,
                "requirements": reqs,
                "test_cases": draft["test_cases"],
            },
        )
        assert update_res.status_code == 422
        assert "无效的需求类型" in update_res.json()["detail"]


# ---------------------------------------------------------------------------
# D15: Adoption tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_adopt_persistent_sdlc_draft_success(db_session, app_client, seed_project):
    """D15: Accept persistent SDLC draft creates WorkItems, Requirements and TestCases atomically."""
    async with await _client(app_client) as c:
        create_res = await c.post(
            "/api/v1/ai-sdlc/drafts",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "提升研发团队发布成功率，减少线上缺陷",
            },
        )
        assert create_res.status_code == 201
        draft = create_res.json()
        draft_id = draft["draft_id"]

        adopt_res = await c.post(
            f"/api/v1/ai-sdlc/drafts/{draft_id}/adopt",
            json={
                "decision": "accept",
                "expected_revision": 1,
                "note": "经评审同意采纳",
            },
        )
        assert adopt_res.status_code == 200
        adopted = adopt_res.json()
        assert adopted["draft_id"] == draft_id
        assert adopted["receipt_id"] is not None
        assert adopted["replayed"] is False
        assert len(adopted["created_requirement_ids"]) == 4
        assert len(adopted["created_work_item_ids"]) == 4
        assert len(adopted["created_test_case_ids"]) >= 2

    # Verify DB state
    from app.models.ai_draft import AIDraft, AIDraftStatus
    from app.models.ai_draft_adoption import AIDraftAdoption

    draft_row = await db_session.get(AIDraft, draft_id)
    assert draft_row is not None
    assert draft_row.status == AIDraftStatus.accepted.value
    assert draft_row.revision == 2

    receipt_result = await db_session.execute(
        select(AIDraftAdoption).where(AIDraftAdoption.draft_id == draft_id)
    )
    receipt = receipt_result.scalar_one_or_none()
    assert receipt is not None
    assert receipt.decision is True

    # JR-M08: adopted requirements are requirement-kind work items.
    assert set(adopted["created_requirement_ids"]) == set(adopted["created_work_item_ids"])
    wis_res = await db_session.execute(
        select(WorkItem).where(WorkItem.project_id == seed_project.id).order_by(WorkItem.created_at)
    )
    wis = list(wis_res.scalars().all())
    assert len(wis) == 4
    assert [wi.requirement_kind for wi in wis] == [
        "business", "stakeholder", "solution_functional", "transition",
    ]
    assert wis[1].parent_id == wis[0].id
    assert wis[2].parent_id == wis[1].id
    assert wis[3].parent_id == wis[0].id
    for wi in wis:
        assert wi.source_summary == "ai_sdlc_draft"

    # Check TestCases linked
    tcs_res = await db_session.execute(
        select(test_case_models.TestCase).where(test_case_models.TestCase.project_id == seed_project.id)
    )
    tcs = list(tcs_res.scalars().all())
    assert len(tcs) >= 2
    for tc in tcs:
        assert tc.ai_generated is True
        assert tc.work_item_id == wis[2].id
        assert tc.requirement_id is None


@pytest.mark.asyncio
async def test_adopt_persistent_sdlc_draft_reject(db_session, app_client, seed_project):
    """D15: Rejecting SDLC draft marks it rejected and creates 0 formal records."""
    async with await _client(app_client) as c:
        create_res = await c.post(
            "/api/v1/ai-sdlc/drafts",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "过时的临时需求",
            },
        )
        draft_id = create_res.json()["draft_id"]

        adopt_res = await c.post(
            f"/api/v1/ai-sdlc/drafts/{draft_id}/adopt",
            json={
                "decision": "reject",
                "expected_revision": 1,
                "note": "业务方向调整，不予采纳",
            },
        )
        assert adopt_res.status_code == 200

    from app.models.ai_draft import AIDraft, AIDraftStatus
    draft_row = await db_session.get(AIDraft, draft_id)
    assert draft_row is not None
    assert draft_row.status == AIDraftStatus.rejected.value


@pytest.mark.asyncio
async def test_adopt_persistent_sdlc_draft_idempotent_replay(app_client, seed_project):
    """D15: Same operation_id returns replayed receipt with same IDs."""
    async with await _client(app_client) as c:
        create_res = await c.post(
            "/api/v1/ai-sdlc/drafts",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "支付网关重试幂等性方案",
            },
        )
        draft_id = create_res.json()["draft_id"]

        op_id = "op-sdlc-replay-1"
        res1 = await c.post(
            f"/api/v1/ai-sdlc/drafts/{draft_id}/adopt",
            json={
                "decision": "accept",
                "expected_revision": 1,
                "operation_id": op_id,
            },
        )
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["replayed"] is False

        # Replay identical request
        res2 = await c.post(
            f"/api/v1/ai-sdlc/drafts/{draft_id}/adopt",
            json={
                "decision": "accept",
                "expected_revision": 1,
                "operation_id": op_id,
            },
        )
        assert res2.status_code == 200
        data2 = res2.json()
        assert data2["replayed"] is True
        assert data2["receipt_id"] == data1["receipt_id"]


@pytest.mark.asyncio
async def test_adopt_persistent_sdlc_draft_replay_conflict_with_different_hash(app_client, seed_project):
    """D15: Replaying same operation_id with different payload returns 409 Conflict."""
    async with await _client(app_client) as c:
        create_res = await c.post(
            "/api/v1/ai-sdlc/drafts",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "会员积分体系改造",
            },
        )
        draft_id = create_res.json()["draft_id"]

        op_id = "op-sdlc-conflict-1"
        res1 = await c.post(
            f"/api/v1/ai-sdlc/drafts/{draft_id}/adopt",
            json={
                "decision": "accept",
                "expected_revision": 1,
                "operation_id": op_id,
                "note": "最初备注",
            },
        )
        assert res1.status_code == 200

        res2 = await c.post(
            f"/api/v1/ai-sdlc/drafts/{draft_id}/adopt",
            json={
                "decision": "accept",
                "expected_revision": 1,
                "operation_id": op_id,
                "note": "修改后的冲突备注",
            },
        )
        assert res2.status_code == 409
        assert "操作 ID 已被其他请求使用" in res2.json()["detail"]


@pytest.mark.asyncio
async def test_adopt_persistent_sdlc_draft_rejects_stale_revision(app_client, seed_project):
    """D15: Stale expected revision returns 409 Conflict."""
    async with await _client(app_client) as c:
        create_res = await c.post(
            "/api/v1/ai-sdlc/drafts",
            json={
                "project_id": str(seed_project.id),
                "raw_text": "订单自动取消机制",
            },
        )
        draft_id = create_res.json()["draft_id"]

        adopt_res = await c.post(
            f"/api/v1/ai-sdlc/drafts/{draft_id}/adopt",
            json={
                "decision": "accept",
                "expected_revision": 99,  # Stale
            },
        )
        assert adopt_res.status_code == 409

