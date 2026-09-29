"""PM Assessment API tests: templates, records, auto-scoring, ranking."""

import uuid

import httpx
import pytest

from app.models.work_item import WorkItem
from app.pm_assessment.service import PMAssessmentService


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


# ---------------------------------------------------------------------------
# Template tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_create_template(db_session, app_client, seed_user):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={
            "name": "测试模板",
            "description": "测试用模板",
            "period_type": "monthly",
            "dimensions": [
                {"name": "交付准时率", "category": "delivery", "weight": 2.0, "auto_score_rule": "on_time_delivery", "sort_order": 1},
                {"name": "缺陷密度", "category": "quality", "weight": 1.5, "auto_score_rule": "defect_density", "sort_order": 2},
            ],
        })
        assert r.status_code == 201
        data = r.json()
        assert data["name"] == "测试模板"
        assert len(data["dimensions"]) == 2
        assert data["dimensions"][0]["name"] == "交付准时率"


@pytest.mark.asyncio
async def test_list_templates(db_session, app_client, seed_user):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        # Create a template first
        await c.post("/api/v1/pm-assessment/templates", json={
            "name": "模板1",
            "period_type": "monthly",
        })
        r = await c.get("/api/v1/pm-assessment/templates")
        assert r.status_code == 200
        assert len(r.json()) >= 1


@pytest.mark.asyncio
async def test_get_template(db_session, app_client, seed_user):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={
            "name": "获取测试",
            "period_type": "quarterly",
        })
        template_id = r.json()["id"]

        r = await c.get(f"/api/v1/pm-assessment/templates/{template_id}")
        assert r.status_code == 200
        assert r.json()["name"] == "获取测试"


@pytest.mark.asyncio
async def test_update_template(db_session, app_client, seed_user):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={
            "name": "更新前",
            "period_type": "monthly",
        })
        template_id = r.json()["id"]

        r = await c.put(f"/api/v1/pm-assessment/templates/{template_id}", json={
            "name": "更新后",
            "description": "已更新",
        })
        assert r.status_code == 200
        assert r.json()["name"] == "更新后"


@pytest.mark.asyncio
async def test_delete_template(db_session, app_client, seed_user):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={
            "name": "删除测试",
        })
        template_id = r.json()["id"]

        r = await c.delete(f"/api/v1/pm-assessment/templates/{template_id}")
        assert r.status_code == 204

        r = await c.get(f"/api/v1/pm-assessment/templates/{template_id}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_create_default_template(db_session, app_client, seed_user):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates/default")
        assert r.status_code == 201
        data = r.json()
        assert data["name"] == "项目经理考核标准模板"
        assert len(data["dimensions"]) == 10  # 10 default dimensions

        # Creating again should return existing
        r2 = await c.post("/api/v1/pm-assessment/templates/default")
        assert r2.status_code == 201
        assert r2.json()["id"] == data["id"]


# ---------------------------------------------------------------------------
# Dimension tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_add_dimension(db_session, app_client, seed_user):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={
            "name": "维度测试模板",
        })
        template_id = r.json()["id"]

        r = await c.post(f"/api/v1/pm-assessment/templates/{template_id}/dimensions", json={
            "name": "自定义维度",
            "category": "innovation",
            "weight": 1.5,
            "auto_score_rule": "innovation_improvement",
        })
        assert r.status_code == 201
        assert r.json()["name"] == "自定义维度"


@pytest.mark.asyncio
async def test_update_dimension(db_session, app_client, seed_user):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={
            "name": "更新维度模板",
            "dimensions": [{"name": "原维度", "category": "delivery", "weight": 1.0}],
        })
        template_id = r.json()["id"]
        dimension_id = r.json()["dimensions"][0]["id"]

        r = await c.put(
            f"/api/v1/pm-assessment/templates/{template_id}/dimensions/{dimension_id}",
            json={"name": "新维度", "weight": 2.0},
        )
        assert r.status_code == 200
        assert r.json()["name"] == "新维度"
        assert r.json()["weight"] == 2.0


@pytest.mark.asyncio
async def test_delete_dimension(db_session, app_client, seed_user):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={
            "name": "删除维度模板",
            "dimensions": [{"name": "待删维度", "category": "delivery"}],
        })
        template_id = r.json()["id"]
        dimension_id = r.json()["dimensions"][0]["id"]

        r = await c.delete(
            f"/api/v1/pm-assessment/templates/{template_id}/dimensions/{dimension_id}"
        )
        assert r.status_code == 204


# ---------------------------------------------------------------------------
# Record tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_create_record(db_session, app_client, seed_user, seed_project):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        # Create template first
        r = await c.post("/api/v1/pm-assessment/templates", json={
            "name": "记录测试模板",
            "dimensions": [
                {"name": "交付", "category": "delivery", "weight": 2.0, "auto_score_rule": "on_time_delivery"},
            ],
        })
        template_id = r.json()["id"]

        r = await c.post("/api/v1/pm-assessment/records", json={
            "template_id": template_id,
            "project_id": str(seed_project.id),
            "pm_user_id": str(seed_user.id),
            "period_start": "2026-06-01",
            "period_end": "2026-06-30",
        })
        assert r.status_code == 201
        data = r.json()
        assert data["status"] == "draft"
        assert len(data["dimension_scores"]) == 1
        assert data["project_name"] == seed_project.name
        assert data["pm_user_name"] is not None


@pytest.mark.asyncio
async def test_list_records(db_session, app_client, seed_user, seed_project):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={
            "name": "列表记录模板",
            "dimensions": [{"name": "D1", "category": "delivery"}],
        })
        template_id = r.json()["id"]

        await c.post("/api/v1/pm-assessment/records", json={
            "template_id": template_id,
            "project_id": str(seed_project.id),
            "pm_user_id": str(seed_user.id),
        })

        r = await c.get("/api/v1/pm-assessment/records")
        assert r.status_code == 200
        assert len(r.json()) >= 1

        # Filter by project
        r = await c.get("/api/v1/pm-assessment/records", params={"project_id": str(seed_project.id)})
        assert r.status_code == 200


@pytest.mark.asyncio
async def test_auto_score_record(db_session, app_client, seed_user, seed_project):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={
            "name": "自动评分模板",
            "dimensions": [
                {"name": "交付准时率", "category": "delivery", "weight": 2.0, "auto_score_rule": "on_time_delivery"},
                {"name": "需求完成率", "category": "delivery", "weight": 1.5, "auto_score_rule": "requirement_completion"},
                {"name": "缺陷密度", "category": "quality", "weight": 2.0, "auto_score_rule": "defect_density"},
            ],
        })
        template_id = r.json()["id"]

        r = await c.post("/api/v1/pm-assessment/records", json={
            "template_id": template_id,
            "project_id": str(seed_project.id),
            "pm_user_id": str(seed_user.id),
        })
        record_id = r.json()["id"]

        # Auto-score
        r = await c.post(f"/api/v1/pm-assessment/records/{record_id}/auto-score", json={"days": 30})
        assert r.status_code == 200
        data = r.json()
        assert data["total_score"] > 0
        assert data["level"] is not None
        assert len(data["dimension_scores"]) == 3
        # Each dimension should have auto_score
        for ds in data["dimension_scores"]:
            assert ds["auto_score"] is not None


@pytest.mark.asyncio
async def test_requirement_completion_counts_implemented_and_verified(
    db_session, seed_user, seed_project
):
    # JR-M08: requirements are requirement-kind work items; completion counts
    # the done class ({done, closed}).
    db_session.add_all(
        [
            WorkItem(
                project_id=seed_project.id,
                reporter_id=seed_user.id,
                title="Done",
                type="story",
                requirement_kind="functional",
                status="done",
                resolution="done",
                revision=1,
            ),
            WorkItem(
                project_id=seed_project.id,
                reporter_id=seed_user.id,
                title="Closed",
                type="story",
                requirement_kind="functional",
                status="closed",
                revision=1,
            ),
            WorkItem(
                project_id=seed_project.id,
                reporter_id=seed_user.id,
                title="In progress",
                type="story",
                requirement_kind="functional",
                status="in_progress",
                revision=1,
            ),
        ]
    )
    await db_session.flush()

    score, evidence = await PMAssessmentService(db_session)._calc_requirement_completion(
        seed_project.id, days=30
    )

    assert score == pytest.approx(200 / 3)
    assert "2/3" in evidence


@pytest.mark.asyncio
async def test_manual_score_override(db_session, app_client, seed_user, seed_project):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={
            "name": "手动评分模板",
            "dimensions": [{"name": "交付", "category": "delivery", "weight": 1.0, "auto_score_rule": "on_time_delivery"}],
        })
        template_id = r.json()["id"]

        r = await c.post("/api/v1/pm-assessment/records", json={
            "template_id": template_id,
            "project_id": str(seed_project.id),
            "pm_user_id": str(seed_user.id),
        })
        record_id = r.json()["id"]
        dimension_id = r.json()["dimension_scores"][0]["dimension_id"]

        # Set manual score
        r = await c.put(
            f"/api/v1/pm-assessment/records/{record_id}/dimensions/{dimension_id}/manual-score",
            json={"manual_score": 85.0, "comment": "手动调整"},
        )
        assert r.status_code == 200
        assert r.json()["manual_score"] == 85.0
        assert r.json()["score"] == 85.0
        assert r.json()["comment"] == "手动调整"


# ---------------------------------------------------------------------------
# Ranking tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pm_ranking(db_session, app_client, seed_user, seed_project):
    async with await _client(app_client) as c:
        r = await c.get("/api/v1/pm-assessment/ranking")
        assert r.status_code == 200
        data = r.json()
        assert "rankings" in data


# ---------------------------------------------------------------------------
# Dashboard tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_assessment_dashboard(db_session, app_client, seed_user, seed_project):
    async with await _client(app_client) as c:
        r = await c.get("/api/v1/pm-assessment/dashboard")
        assert r.status_code == 200
        data = r.json()
        assert "status_counts" in data
        assert "level_distribution" in data
        assert "recent_records" in data

        # With project filter
        r = await c.get("/api/v1/pm-assessment/dashboard", params={"project_id": str(seed_project.id)})
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# Error handling tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_template_not_found(db_session, app_client, seed_user):
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/pm-assessment/templates/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_record_not_found(db_session, app_client, seed_user):
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/pm-assessment/records/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_create_record_invalid_template(db_session, app_client, seed_user, seed_project):
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/records", json={
            "template_id": str(uuid.uuid4()),
            "project_id": str(seed_project.id),
            "pm_user_id": str(seed_user.id),
        })
        assert r.status_code == 400


# ---------------------------------------------------------------------------
# Router gap coverage
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_template_requires_admin(db_session, app_client, seed_user):
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={"name": "非管理员"})
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_list_templates_active_only(db_session, app_client, seed_user):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        await c.post("/api/v1/pm-assessment/templates", json={"name": "活跃模板"})
        r = await c.get("/api/v1/pm-assessment/templates", params={"active_only": "true"})
        assert r.status_code == 200
        assert all(item["is_active"] for item in r.json())


@pytest.mark.asyncio
async def test_update_unknown_dimension_404(db_session, app_client, seed_user):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={"name": "维度404"})
        template_id = r.json()["id"]
        r = await c.put(
            f"/api/v1/pm-assessment/templates/{template_id}/dimensions/{uuid.uuid4()}",
            json={"name": "不存在"},
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_delete_unknown_dimension_404(db_session, app_client, seed_user):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={"name": "维度删除404"})
        template_id = r.json()["id"]
        r = await c.delete(
            f"/api/v1/pm-assessment/templates/{template_id}/dimensions/{uuid.uuid4()}"
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_list_records_with_filters(db_session, app_client, seed_user, seed_project):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={
            "name": "过滤模板",
            "dimensions": [{"name": "D1", "category": "delivery"}],
        })
        template_id = r.json()["id"]
        await c.post("/api/v1/pm-assessment/records", json={
            "template_id": template_id,
            "project_id": str(seed_project.id),
            "pm_user_id": str(seed_user.id),
        })
        r = await c.get("/api/v1/pm-assessment/records", params={
            "pm_user_id": str(seed_user.id),
            "status": "draft",
        })
        assert r.status_code == 200
        assert len(r.json()) >= 1


async def _create_record(c, seed_user, seed_project):
    r = await c.post("/api/v1/pm-assessment/templates", json={
        "name": f"生命周期模板-{uuid.uuid4().hex[:6]}",
        "dimensions": [{"name": "D1", "category": "delivery"}],
    })
    template_id = r.json()["id"]
    r = await c.post("/api/v1/pm-assessment/records", json={
        "template_id": template_id,
        "project_id": str(seed_project.id),
        "pm_user_id": str(seed_user.id),
    })
    return r.json()["id"]


@pytest.mark.asyncio
async def test_get_update_delete_record(db_session, app_client, seed_user, seed_project):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        record_id = await _create_record(c, seed_user, seed_project)

        r = await c.get(f"/api/v1/pm-assessment/records/{record_id}")
        assert r.status_code == 200

        r = await c.put(f"/api/v1/pm-assessment/records/{record_id}", json={
            "comment": "补充说明",
        })
        assert r.status_code == 200
        assert r.json()["comment"] == "补充说明"

        r = await c.delete(f"/api/v1/pm-assessment/records/{record_id}")
        assert r.status_code == 204
        r = await c.get(f"/api/v1/pm-assessment/records/{record_id}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_auto_score_without_dimensions_returns_400(
    db_session, app_client, seed_user, seed_project
):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/pm-assessment/templates", json={"name": "空模板"})
        template_id = r.json()["id"]
        r = await c.post("/api/v1/pm-assessment/records", json={
            "template_id": template_id,
            "project_id": str(seed_project.id),
            "pm_user_id": str(seed_user.id),
        })
        record_id = r.json()["id"]
        r = await c.post(
            f"/api/v1/pm-assessment/records/{record_id}/auto-score", json={"days": 30}
        )
        assert r.status_code == 400


@pytest.mark.asyncio
async def test_manual_score_unknown_dimension_404(
    db_session, app_client, seed_user, seed_project
):
    seed_user.role = "admin"
    async with await _client(app_client) as c:
        record_id = await _create_record(c, seed_user, seed_project)
        r = await c.put(
            f"/api/v1/pm-assessment/records/{record_id}/dimensions/{uuid.uuid4()}/manual-score",
            json={"manual_score": 50.0},
        )
        assert r.status_code == 404
