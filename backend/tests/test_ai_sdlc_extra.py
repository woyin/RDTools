"""Extra coverage tests for app.ai_sdlc.service (inference fallbacks, missing project)."""

import uuid

import pytest
from fastapi import HTTPException

from app.ai_sdlc.schemas import AISDLCRequest
from app.ai_sdlc.service import (
    _first_clause,
    _infer_metric,
    _infer_outcome,
    _infer_stakeholder,
    build_sdlc_plan,
    ensure_project_exists,
)


def test_first_clause_truncates_when_no_separator():
    text = "长" * 120
    assert _first_clause(text) == "长" * 80


def test_infer_outcome_strips_prefixes():
    assert _infer_outcome("希望提升交付速度") == "提升交付速度"
    assert _infer_outcome("需要优化协作方式，越快越好") == "优化协作方式"
    assert _infer_outcome("实现自动化巡检") == "自动化巡检"


def test_infer_metric_default_when_no_keyword():
    assert _infer_metric("无关目标", "完全不含任何关键词") == "目标达成率"


def test_infer_metric_matches_keywords():
    assert _infer_metric("降低成本", "") == "人工处理成本"
    assert _infer_metric("", "提升发布稳定性") == "发布成功率"


def test_infer_stakeholder_customer_fallback():
    # Contains 客户 but none of the specific candidate personas.
    assert _infer_stakeholder("客户体验需要改善") == "客户"


def test_infer_stakeholder_default():
    assert _infer_stakeholder("完全无关的文本") == "业务干系人"


def test_build_sdlc_plan_with_fallback_inference():
    request = AISDLCRequest(project_id=uuid.uuid4(), raw_text="加强团队沟通协作")
    plan = build_sdlc_plan(request)
    assert plan.value_outcome == "加强团队沟通协作"
    assert plan.value_metric == "目标达成率"
    assert plan.stakeholder == "业务干系人"
    assert len(plan.requirements) == 4
    assert len(plan.test_cases) == 2
    assert plan.created is False


@pytest.mark.asyncio
async def test_ensure_project_exists_raises_for_missing_project(db_session):
    with pytest.raises(HTTPException) as exc:
        await ensure_project_exists(db_session, uuid.uuid4())
    assert exc.value.status_code == 404
    assert exc.value.detail == "项目不存在"


@pytest.mark.asyncio
async def test_ensure_project_exists_passes_for_existing_project(db_session, seed_project):
    # Should not raise
    await ensure_project_exists(db_session, seed_project.id)
