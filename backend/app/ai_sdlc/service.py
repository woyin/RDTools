"""AI SDLC Orchestrator service.

The first version uses deterministic planning so the flow is useful and testable
without requiring live LLM credentials. A later version can swap the planner with
an AI provider while keeping the same persistence contract.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_sdlc.schemas import (
    AISDLCPlanResponse,
    AISDLCRequest,
    AISDLCRequirementDraft,
    AISDLCTestCaseDraft,
    SDLCPersistentDraftResponse,
    SDLCPersistentDraftUpdate,
    SDLCRequirementDraftItem,
    SDLCTestCaseDraftItem,
    VALID_REQUIREMENT_TYPES,
    VALID_TEST_CASE_TYPES,
)
from app.ai.drafts.adoption import decide_draft
from app.ai.drafts.schemas import AIDraftCreate, AIDraftDecisionRequest
from app.core.permissions import ensure_project_permission
from app.models.ai_draft import AIDraft, AIDraftKind, AIDraftStatus
from app.models.permission import PermissionAction, PermissionResource
from app.models.project import Project
from app.models.test_case import TestCase
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemPriority, WorkItemStatus, WorkItemType
from app.work_items.access import WorkItemPrincipal
from app.work_items.commands import (
    allocate_work_item_number,
    assign_backlog_tail_rank,
    create_work_item as create_work_item_command,
)
from app.work_items.schemas import WorkItemCreate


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
            title="过渡方案：上线、迁移与价值验证准备",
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
    # JR-M08: requirements merged into work items — the plan creates
    # requirement-kind work items directly (epic roots, story children).
    created_work_items: list[WorkItem] = []
    created_work_item_ids: list[uuid.UUID] = []

    for draft in plan.requirements:
        parent_id = (
            created_work_items[draft.parent_index].id
            if draft.parent_index is not None
            else None
        )
        work_item = WorkItem(
            project_id=request.project_id,
            title=draft.title,
            description=draft.description,
            type=WorkItemType.epic.value if parent_id is None else WorkItemType.story.value,
            status="needs_triage",
            priority=draft.priority,
            reporter_id=current_user.id,
            acceptance_criteria=draft.acceptance_criteria,
            tags=_tags_for(draft),
            requirement_kind=draft.type,
            business_value=draft.business_value,
            value_outcome=draft.value_outcome,
            value_metric=draft.value_metric,
            stakeholder=draft.stakeholder,
            source_summary="ai_sdlc_orchestrator",
            parent_id=parent_id,
        )
        if request.project_id:
            work_item.number = await allocate_work_item_number(db, request.project_id)
            await assign_backlog_tail_rank(db, work_item, request.project_id)
        db.add(work_item)
        await db.flush()
        created_work_items.append(work_item)
        created_work_item_ids.append(work_item.id)

    created_test_case_ids: list[uuid.UUID] = []
    for draft in plan.test_cases:
        target_work_item = created_work_items[draft.requirement_index]
        test_case = TestCase(
            project_id=request.project_id,
            work_item_id=target_work_item.id,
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

    plan.created = True
    # Response shape unchanged: "requirement" ids are the work item ids that
    # carry the requirement_kind (JR-M08).
    plan.created_requirement_ids = created_work_item_ids
    plan.created_work_item_ids = created_work_item_ids
    plan.created_test_case_ids = created_test_case_ids
    return plan


# ---------------------------------------------------------------------------
# D14: Persistent SDLC Draft Implementation
# ---------------------------------------------------------------------------


def _collect_requirement_parents(
    requirements: list[dict],
) -> tuple[set[str], dict[str, str | None]]:
    """Validate requirement entries and return their ids and parent links."""
    from fastapi import HTTPException

    req_ids: set[str] = set()
    parent_map: dict[str, str | None] = {}
    for req in requirements:
        item_id = req.get("item_id")
        if not item_id or not isinstance(item_id, str):
            raise HTTPException(status_code=422, detail="需求条目缺少有效的 item_id")
        if item_id in req_ids:
            raise HTTPException(status_code=422, detail=f"需求条目 ID 重复: {item_id}")
        req_ids.add(item_id)

        req_type = req.get("type")
        if req_type not in VALID_REQUIREMENT_TYPES:
            raise HTTPException(status_code=422, detail=f"无效的需求类型: {req_type}")

        parent_map[item_id] = req.get("parent_item_id")
    return req_ids, parent_map


def _check_requirement_parents(
    req_ids: set[str], parent_map: dict[str, str | None]
) -> None:
    """Reject dangling and self-referential parent_item_id references."""
    from fastapi import HTTPException

    for item_id, parent_id in parent_map.items():
        if parent_id is None:
            continue
        if parent_id not in req_ids:
            raise HTTPException(
                status_code=422,
                detail=f"需求 '{item_id}' 引用了不存在的父需求: {parent_id}",
            )
        if parent_id == item_id:
            raise HTTPException(
                status_code=422,
                detail=f"需求 '{item_id}' 不能将自身作为父需求",
            )


def _check_requirement_cycles(
    req_ids: set[str], parent_map: dict[str, str | None]
) -> None:
    """Reject cycles in the requirement parent chain."""
    from fastapi import HTTPException

    for item_id in req_ids:
        visited: set[str] = set()
        curr: str | None = item_id
        while curr is not None:
            if curr in visited:
                raise HTTPException(
                    status_code=422,
                    detail=f"需求父子关系中检测到循环依赖: 涉及 {curr}",
                )
            visited.add(curr)
            curr = parent_map.get(curr)


def _validate_draft_test_cases(test_cases: list[dict], req_ids: set[str]) -> None:
    """Validate test case entries and their requirement references."""
    from fastapi import HTTPException

    tc_ids: set[str] = set()
    for tc in test_cases:
        tc_id = tc.get("item_id")
        if not tc_id or not isinstance(tc_id, str):
            raise HTTPException(status_code=422, detail="测试用例缺少有效的 item_id")
        if tc_id in tc_ids:
            raise HTTPException(status_code=422, detail=f"测试用例 ID 重复: {tc_id}")
        tc_ids.add(tc_id)

        tc_type = tc.get("type")
        if tc_type not in VALID_TEST_CASE_TYPES:
            raise HTTPException(status_code=422, detail=f"无效的测试用例类型: {tc_type}")

        req_ref = tc.get("requirement_item_id")
        if not req_ref or req_ref not in req_ids:
            raise HTTPException(
                status_code=422,
                detail=f"测试用例 '{tc.get('title')}' 关联了不存在的需求: {req_ref}",
            )


def validate_sdlc_draft_graph(
    requirements: list[dict], test_cases: list[dict]
) -> None:
    """Validate hierarchy, reference integrity, and types in an SDLC draft."""
    from fastapi import HTTPException

    if not requirements:
        raise HTTPException(status_code=422, detail="SDLC 草稿至少需要一个需求条目")

    req_ids, parent_map = _collect_requirement_parents(requirements)

    # Check dangling parent_item_id
    _check_requirement_parents(req_ids, parent_map)

    # Check for cycles
    _check_requirement_cycles(req_ids, parent_map)

    # Check test cases
    _validate_draft_test_cases(test_cases, req_ids)


def format_sdlc_draft_response(draft: AIDraft) -> SDLCPersistentDraftResponse:
    payload = draft.payload or {}
    requirements = [
        SDLCRequirementDraftItem(**r) for r in payload.get("requirements", [])
    ]
    test_cases = [
        SDLCTestCaseDraftItem(**t) for t in payload.get("test_cases", [])
    ]
    return SDLCPersistentDraftResponse(
        draft_id=draft.id,
        project_id=draft.project_id,
        kind=draft.kind,
        status=draft.status,
        revision=draft.revision,
        generation_mode=draft.generation_mode or "deterministic_template",
        generation_model=draft.generation_model,
        raw_text=payload.get("raw_text", ""),
        value_outcome=payload.get("value_outcome", ""),
        value_metric=payload.get("value_metric", ""),
        stakeholder=payload.get("stakeholder", ""),
        business_value=payload.get("business_value", ""),
        requirements=requirements,
        test_cases=test_cases,
        created_at=draft.created_at.isoformat() if draft.created_at else None,
        updated_at=draft.updated_at.isoformat() if draft.updated_at else None,
    )


async def create_persistent_sdlc_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    project_id: uuid.UUID,
    raw_text: str,
) -> AIDraft:
    """Create a new versioned, persistent SDLC draft (D14)."""
    await ensure_project_exists(db, project_id)
    await ensure_project_permission(
        db, principal.user, project_id, PermissionResource.requirements, PermissionAction.create
    )

    plan = build_sdlc_plan(AISDLCRequest(project_id=project_id, raw_text=raw_text))

    normalized_reqs: list[dict] = []
    for i, req in enumerate(plan.requirements):
        item_id = f"req-{i + 1}"
        parent_item_id = f"req-{req.parent_index + 1}" if req.parent_index is not None else None
        normalized_reqs.append({
            "item_id": item_id,
            "title": req.title,
            "description": req.description,
            "type": req.type,
            "priority": req.priority,
            "parent_item_id": parent_item_id,
            "business_value": req.business_value,
            "value_outcome": req.value_outcome,
            "value_metric": req.value_metric,
            "stakeholder": req.stakeholder,
            "acceptance_criteria": req.acceptance_criteria,
        })

    normalized_tcs: list[dict] = []
    for j, tc in enumerate(plan.test_cases):
        item_id = f"tc-{j + 1}"
        req_ref = f"req-{tc.requirement_index + 1}"
        normalized_tcs.append({
            "item_id": item_id,
            "title": tc.title,
            "description": tc.description,
            "steps": tc.steps,
            "expected_result": tc.expected_result,
            "priority": tc.priority,
            "type": tc.type,
            "requirement_item_id": req_ref,
        })

    validate_sdlc_draft_graph(normalized_reqs, normalized_tcs)

    payload = {
        "raw_text": plan.raw_text,
        "value_outcome": plan.value_outcome,
        "value_metric": plan.value_metric,
        "stakeholder": plan.stakeholder,
        "business_value": plan.business_value,
        "requirements": normalized_reqs,
        "test_cases": normalized_tcs,
    }

    create = AIDraftCreate(
        kind=AIDraftKind.sdlc,
        project_id=project_id,
        payload=payload,
        generation_mode="deterministic_template",
        generation_model="template:deterministic_v1",
        prompt_version="v1",
    )
    create.validate_payload()

    draft = AIDraft(
        project_id=project_id,
        kind=AIDraftKind.sdlc.value,
        created_by=principal.user.id,
        payload=payload,
        generation_mode="deterministic_template",
        generation_model="template:deterministic_v1",
        prompt_version="v1",
        revision=1,
        status=AIDraftStatus.pending.value,
    )
    db.add(draft)
    await db.flush()
    await db.refresh(draft)
    return draft


async def get_persistent_sdlc_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
) -> AIDraft:
    """Retrieve an SDLC draft by ID with permission checks."""
    from fastapi import HTTPException

    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != AIDraftKind.sdlc.value:
        raise HTTPException(status_code=404, detail="SDLC 草稿不存在")

    await ensure_project_permission(
        db, principal.user, draft.project_id, PermissionResource.requirements, PermissionAction.view
    )
    return draft


async def update_persistent_sdlc_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    update_data: SDLCPersistentDraftUpdate,
) -> AIDraft:
    """Update requirements and test cases in an SDLC draft with optimistic concurrency."""
    from fastapi import HTTPException

    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != AIDraftKind.sdlc.value:
        raise HTTPException(status_code=404, detail="SDLC 草稿不存在")

    await ensure_project_permission(
        db, principal.user, draft.project_id, PermissionResource.requirements, PermissionAction.edit
    )

    if draft.status != AIDraftStatus.pending.value:
        raise HTTPException(status_code=409, detail="草稿已被处理，不能修改")

    if draft.revision != update_data.expected_revision:
        raise HTTPException(
            status_code=409,
            detail=f"草稿版本冲突：当前版本为 {draft.revision}，提交版本为 {update_data.expected_revision}",
        )

    req_dicts = [r.model_dump() for r in update_data.requirements]
    tc_dicts = [t.model_dump() for t in update_data.test_cases]

    validate_sdlc_draft_graph(req_dicts, tc_dicts)

    current_payload = dict(draft.payload or {})
    current_payload["requirements"] = req_dicts
    current_payload["test_cases"] = tc_dicts
    if update_data.value_outcome is not None:
        current_payload["value_outcome"] = update_data.value_outcome
    if update_data.value_metric is not None:
        current_payload["value_metric"] = update_data.value_metric
    if update_data.stakeholder is not None:
        current_payload["stakeholder"] = update_data.stakeholder
    if update_data.business_value is not None:
        current_payload["business_value"] = update_data.business_value

    draft.payload = current_payload
    draft.revision += 1
    db.add(draft)
    await db.flush()
    await db.refresh(draft)
    return draft


async def list_persistent_sdlc_drafts(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    project_id: uuid.UUID | None = None,
    limit: int = 50,
) -> list[AIDraft]:
    """List pending SDLC drafts for a project."""
    stmt = (
        select(AIDraft)
        .where(
            AIDraft.kind == AIDraftKind.sdlc.value,
            AIDraft.status == AIDraftStatus.pending.value,
        )
        .order_by(AIDraft.created_at.desc())
        .limit(limit)
    )
    if project_id is not None:
        stmt = stmt.where(AIDraft.project_id == project_id)
        await ensure_project_permission(
            db, principal.user, project_id, PermissionResource.requirements, PermissionAction.view
        )

    result = await db.execute(stmt)
    return list(result.scalars().all())


# ---------------------------------------------------------------------------
# D15: Adoption Implementation
# ---------------------------------------------------------------------------


def _tags_for_dict(req: dict) -> str:
    return ", ".join([
        f"value:{req.get('value_outcome', '')}",
        f"metric:{req.get('value_metric', '')}",
        f"persona:{req.get('stakeholder', '')}",
        f"requirement_type:{req.get('type', '')}",
    ])


def _sdlc_tree_depth(parent_of: dict[str, Any], item_id: str) -> int:
    """Depth of a draft requirement entry inside the draft tree."""
    depth = 0
    cursor = parent_of.get(item_id)
    while cursor is not None:
        depth += 1
        cursor = parent_of.get(cursor)
    return depth


def _sdlc_tree_type(parent_of: dict[str, Any], item_id: str) -> WorkItemType:
    """Work item type implied by the draft tree depth (JR-M02)."""
    depth = _sdlc_tree_depth(parent_of, item_id)
    if depth == 0:
        return WorkItemType.epic
    if depth == 1:
        return WorkItemType.story
    return WorkItemType.subtask


async def _create_sdlc_work_item(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft: AIDraft,
    req: dict,
    parent_of: dict[str, Any],
    item_to_entities: dict[str, WorkItem],
) -> WorkItem:
    """Create the work item that carries one draft requirement entry."""
    parent_item_id = req.get("parent_item_id")
    parent_wi_id = item_to_entities[parent_item_id].id if parent_item_id else None

    prio = req.get("priority", "medium")
    try:
        wi_prio = WorkItemPriority(prio)
    except ValueError:
        wi_prio = WorkItemPriority.medium

    wi_create = WorkItemCreate(
        title=req["title"],
        description=req.get("description"),
        type=_sdlc_tree_type(parent_of, req["item_id"]),
        status=WorkItemStatus.needs_triage,
        priority=wi_prio,
        project_id=draft.project_id,
        parent_id=parent_wi_id,
        acceptance_criteria=req.get("acceptance_criteria"),
        tags=_tags_for_dict(req),
        requirement_kind=req["type"],
        business_value=req.get("business_value"),
        value_outcome=req.get("value_outcome"),
        value_metric=req.get("value_metric"),
        stakeholder=req.get("stakeholder"),
        source_summary="ai_sdlc_draft",
    )
    return await create_work_item_command(
        db, principal, wi_create, entrypoint="ai_sdlc_adoption"
    )


async def _create_sdlc_work_items(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft: AIDraft,
    requirements: list[dict],
    parent_of: dict[str, Any],
) -> tuple[dict[str, WorkItem], list[WorkItem]]:
    """Create one work item per requirement entry, parents before children.

    JR-M08: requirements merged into work items — one WorkItem per draft
    entry, carrying requirement_kind and the value fields.
    """
    from fastapi import HTTPException

    remaining = list(requirements)
    item_to_entities: dict[str, WorkItem] = {}
    created_work_items: list[WorkItem] = []

    while remaining:
        progress = False
        next_remaining = []
        for req in remaining:
            parent_item_id = req.get("parent_item_id")
            if parent_item_id is not None and parent_item_id not in item_to_entities:
                next_remaining.append(req)
                continue

            work_item = await _create_sdlc_work_item(
                db, principal, draft, req, parent_of, item_to_entities
            )
            item_to_entities[req["item_id"]] = work_item
            created_work_items.append(work_item)
            progress = True

        if not progress and next_remaining:
            raise HTTPException(status_code=422, detail="需求层级无法按拓扑序构建")
        remaining = next_remaining
    return item_to_entities, created_work_items


async def _create_sdlc_test_cases(
    db: AsyncSession,
    draft: AIDraft,
    test_cases: list[dict],
    item_to_entities: dict[str, WorkItem],
) -> list[TestCase]:
    """Create one formal test case per draft entry, linked to its work item."""
    created_test_cases: list[TestCase] = []
    for tc in test_cases:
        req_ref = tc["requirement_item_id"]
        target_wi = item_to_entities[req_ref]
        test_case = TestCase(
            project_id=draft.project_id,
            work_item_id=target_wi.id,
            title=tc["title"],
            description=tc.get("description", ""),
            steps=tc.get("steps", ""),
            expected_result=tc.get("expected_result", ""),
            priority=tc.get("priority", "medium"),
            type=tc.get("type", "functional"),
            ai_generated=True,
        )
        db.add(test_case)
        await db.flush()
        await db.refresh(test_case)
        created_test_cases.append(test_case)
    return created_test_cases


async def _write_formal_sdlc_records(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft: AIDraft,
) -> list[dict[str, Any]]:
    """Persist a validated draft graph as formal work items and test cases."""
    payload = draft.payload or {}
    requirements: list[dict] = payload.get("requirements", [])
    test_cases: list[dict] = payload.get("test_cases", [])

    validate_sdlc_draft_graph(requirements, test_cases)

    # JR-M02: the hierarchy rules constrain (type, parent) pairs, so the
    # draft tree maps to work item types by depth: epic roots, story at
    # depth 1, subtask below. Deeper chains than epic→story→subtask are
    # rejected by the same rules on write.
    parent_of = {req["item_id"]: req.get("parent_item_id") for req in requirements}

    # Topological creation: parents before children.
    item_to_entities, created_work_items = await _create_sdlc_work_items(
        db, principal, draft, requirements, parent_of
    )
    created_test_cases = await _create_sdlc_test_cases(
        db, draft, test_cases, item_to_entities
    )

    records: list[dict[str, Any]] = []
    for wi in created_work_items:
        records.append({"kind": "work_item", "id": str(wi.id)})
    for tc in created_test_cases:
        records.append({"kind": "test_case", "id": str(tc.id)})
    return records


async def adopt_persistent_sdlc_draft(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft_id: uuid.UUID,
    request: AIDraftDecisionRequest,
) -> dict[str, Any]:
    """Adopt or reject a persistent SDLC draft (D15)."""
    from fastapi import HTTPException

    draft = await db.get(AIDraft, draft_id)
    if draft is None or draft.kind != AIDraftKind.sdlc.value:
        raise HTTPException(status_code=404, detail="SDLC 草稿不存在")

    if request.decision == "accept":
        await ensure_project_permission(
            db, principal.user, draft.project_id, PermissionResource.requirements, PermissionAction.create
        )
        await ensure_project_permission(
            db, principal.user, draft.project_id, PermissionResource.work_items, PermissionAction.create
        )

    async def _formal_writer(db_sess, princ, d, req):
        return await _write_formal_sdlc_records(db_sess, princ, d)

    result = await decide_draft(
        db,
        principal,
        draft_id,
        request,
        formal_writer=_formal_writer,
    )
    return result

