"""AI SDLC Orchestrator service.

The first version uses deterministic planning so the flow is useful and testable
without requiring live LLM credentials. A later version can swap the planner with
an AI provider while keeping the same persistence contract.
"""

from __future__ import annotations

import re
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_sdlc.schemas import AISDLCPlanResponse, AISDLCRequest, AISDLCRequirementDraft, AISDLCTestCaseDraft
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.test_case import TestCase
from app.models.user import User
from app.models.work_item import WorkItem


def _first_clause(text: str) -> str:
    normalized = re.sub(r"\s+", " ", text.strip())
    for sep in ["，", ",", "。", ".", "；", ";", "\n"]:
        if sep in normalized:
            return normalized.split(sep)[0].strip() or normalized
    return normalized[:80]


def _infer_outcome(text: str) -> str:
    clause = _first_clause(text)
    if clause.startswith(("希望", "需要", "实现")):
        clause = clause[2:]
    return clause or "提升业务价值"


def _infer_metric(outcome: str, text: str) -> str:
    candidates = [
        ("续费", "续费率"),
        ("转化", "转化率"),
        ("成本", "人工处理成本"),
        ("效率", "处理时长"),
        ("满意", "满意度"),
        ("质量", "缺陷率"),
        ("发布", "发布成功率"),
    ]
    haystack = f"{outcome} {text}"
    for keyword, metric in candidates:
        if keyword in haystack:
            return metric
    return "目标达成率"


def _infer_stakeholder(text: str) -> str:
    candidates = ["企业客户", "客户成功团队", "采购经理", "运营负责人", "研发经理", "客服主管", "财务负责人", "用户"]
    for candidate in candidates:
        if candidate in text:
            return candidate
    if "客户" in text:
        return "客户"
    return "业务干系人"


def build_sdlc_plan(request: AISDLCRequest) -> AISDLCPlanResponse:
    text = request.raw_text.strip()
    outcome = _infer_outcome(text)
    metric = _infer_metric(outcome, text)
    stakeholder = _infer_stakeholder(text)
    business_value = f"围绕“{outcome}”，通过可验证的解决方案减少浪费、提升业务结果。"

    requirements = [
        AISDLCRequirementDraft(
            title=f"业务目标：{outcome}",
            description=text,
            type="business",
            priority="high",
            parent_index=None,
            business_value=business_value,
            value_outcome=outcome,
            value_metric=metric,
            stakeholder=stakeholder,
            acceptance_criteria=f"{metric}相对当前基线有可观测改善，并能在价值地图中追踪。",
        ),
        AISDLCRequirementDraft(
            title=f"干系人诉求：{stakeholder}需要可感知的价值改善",
            description=f"明确{stakeholder}在该目标下的场景、痛点、决策标准和验收方式。",
            type="stakeholder",
            priority="high",
            parent_index=0,
            business_value=business_value,
            value_outcome=outcome,
            value_metric=metric,
            stakeholder=stakeholder,
            acceptance_criteria=f"{stakeholder}确认场景、指标和验收标准完整。",
        ),
        AISDLCRequirementDraft(
            title=f"解决方案：支撑{outcome}的核心能力",
            description=f"交付最小可用能力，采集{metric}并支持后续验证。",
            type="solution_functional",
            priority="high",
            parent_index=1,
            business_value=business_value,
            value_outcome=outcome,
            value_metric=metric,
            stakeholder=stakeholder,
            acceptance_criteria=f"核心路径可用，{metric}埋点完整，异常路径有提示和恢复方案。",
        ),
        AISDLCRequirementDraft(
            title=f"过渡方案：上线、迁移与价值验证准备",
            description="准备灰度发布、数据口径、培训/通知和回滚方案，确保从交付过渡到价值验证。",
            type="transition",
            priority="medium",
            parent_index=0,
            business_value=business_value,
            value_outcome=outcome,
            value_metric=metric,
            stakeholder=stakeholder,
            acceptance_criteria="灰度、回滚、数据看板和干系人验收节奏已确认。",
        ),
    ]
    test_cases = [
        AISDLCTestCaseDraft(
            title=f"验证{outcome}核心路径",
            description="覆盖主要成功路径，确认解决方案能支撑业务目标。",
            steps=f"1. 准备{stakeholder}典型场景数据\n2. 执行核心流程\n3. 检查结果和{metric}埋点",
            expected_result=f"流程成功完成，{metric}数据被记录，可进入价值地图验证。",
            priority="high",
            type="functional",
            requirement_index=2,
        ),
        AISDLCTestCaseDraft(
            title=f"验证{outcome}异常和回退路径",
            description="覆盖异常输入、系统失败或指标采集失败时的恢复能力。",
            steps="1. 构造异常条件\n2. 执行业务流程\n3. 检查提示、回滚和审计记录",
            expected_result="用户得到明确反馈，系统保持一致性，风险可追踪。",
            priority="medium",
            type="integration",
            requirement_index=2,
        ),
    ]
    return AISDLCPlanResponse(
        project_id=request.project_id,
        raw_text=text,
        value_outcome=outcome,
        value_metric=metric,
        stakeholder=stakeholder,
        business_value=business_value,
        requirements=requirements,
        test_cases=test_cases,
    )


def _tags_for(draft: AISDLCRequirementDraft) -> str:
    return ", ".join([
        f"value:{draft.value_outcome}",
        f"metric:{draft.value_metric}",
        f"persona:{draft.stakeholder}",
        f"requirement_type:{draft.type}",
    ])


async def ensure_project_exists(db: AsyncSession, project_id: uuid.UUID) -> None:
    result = await db.execute(select(Project.id).where(Project.id == project_id))
    if result.scalar_one_or_none() is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="项目不存在")


async def apply_sdlc_plan(db: AsyncSession, current_user: User, request: AISDLCRequest) -> AISDLCPlanResponse:
    await ensure_project_exists(db, request.project_id)
    plan = build_sdlc_plan(request)
    created_requirements: list[Requirement] = []
    created_work_item_ids: list[uuid.UUID] = []

    for index, draft in enumerate(plan.requirements):
        parent_id = created_requirements[draft.parent_index].id if draft.parent_index is not None else None
        work_item = WorkItem(
            project_id=request.project_id,
            title=draft.title,
            description=draft.description,
            type="requirement",
            status="needs_triage",
            priority=draft.priority,
            reporter_id=current_user.id,
            acceptance_criteria=draft.acceptance_criteria,
            tags=_tags_for(draft),
            source_summary="ai_sdlc_orchestrator",
        )
        db.add(work_item)
        await db.flush()
        requirement = Requirement(
            project_id=request.project_id,
            parent_id=parent_id,
            work_item_id=work_item.id,
            title=draft.title,
            description=draft.description,
            type=draft.type,
            priority=draft.priority,
            reporter_id=current_user.id,
            acceptance_criteria=draft.acceptance_criteria,
            business_value=draft.business_value,
            value_outcome=draft.value_outcome,
            value_metric=draft.value_metric,
            stakeholder=draft.stakeholder,
            sort_order=index,
        )
        db.add(requirement)
        await db.flush()
        created_requirements.append(requirement)
        created_work_item_ids.append(work_item.id)

    created_test_case_ids: list[uuid.UUID] = []
    for draft in plan.test_cases:
        requirement = created_requirements[draft.requirement_index]
        test_case = TestCase(
            project_id=request.project_id,
            requirement_id=requirement.id,
            work_item_id=requirement.work_item_id,
            title=draft.title,
            description=draft.description,
            steps=draft.steps,
            expected_result=draft.expected_result,
            priority=draft.priority,
            type=draft.type,
            ai_generated=True,
        )
        db.add(test_case)
        await db.flush()
        created_test_case_ids.append(test_case.id)

    for requirement in created_requirements:
        await db.refresh(requirement)

    plan.created = True
    plan.created_requirement_ids = [requirement.id for requirement in created_requirements]
    plan.created_work_item_ids = created_work_item_ids
    plan.created_test_case_ids = created_test_case_ids
    return plan
