"""Unified work item router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.prompt_versions import REQUIREMENT_DECOMPOSE_VERSION, REQUIREMENT_PARSE_VERSION, REQUIREMENT_REFINE_VERSION
from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.metrics.wip import DEFAULT_WIP_LIMITS
from app.models.coding_agent_run import CodingAgentRun
from app.models.project import Project
from app.models.sprint import SPRINT_BOARD_BUCKETS, Sprint, SprintItem, SprintStatus
from app.models.lean_kanban import KanbanBoard, KanbanColumn
from app.models.work_item import WorkItem, WorkItemLink, WorkItemLinkType, WorkItemType
from app.work_items.categories import statuses_in_category
from app.audit_logs.service import AuditService
from app.work_items.access import (
    WorkItemPrincipal,
    ensure_work_item_access,
    get_visible_work_item,
    visible_work_items_query,
)
from app.work_items.dependencies import (
    WorkItemLinkConflict,
    WorkItemLinkScopeError,
    create_work_item_link as create_dependency_link,
)
from app.work_items import commands
from app.work_items.keys import resolve_work_item_key
from app.ai.drafts.schemas import (
    AIDecompositionGenerateRequest,
    AIDraftDecisionRequest,
    AIDraftResponse,
    AcceptanceChecklistReviewUpdate,
    DecompositionReviewUpdate,
    IntakeDraftReviewUpdate,
    RequirementRefinementUpdate,
    TriageReviewUpdate,
)
from app.work_items.schemas import (
    IntakeDraftBatchAdoptRequest,
    IntakeDraftBatchCreate,
    IntakeDraftAdoptRequest,
    IntakeDraftCreate,
    BulkEditRequest,
    BulkOperationRequest,
    BulkOperationResponse,
    BulkStatusUpdateRequest,
    IntakeCreate,
    IntakeImportFailure,
    IntakeImportRequest,
    IntakeImportResponse,
    IntakePreviewResponse,
    IntakeResponse,
    WorkItemCreate,
    WorkItemLinkCreate,
    WorkItemLinkItemBrief,
    WorkItemLinkResponse,
    WorkItemRankRequest,
    WorkItemResponse,
    WorkItemStatusUpdate,
    WorkItemTransitionTarget,
    WorkItemTransitionsResponse,
    WorkItemUpdate,
    BoardColumn,
    ProjectBoardResponse,
    ProjectBoardSprint,
)
from app.work_items.intake_draft import (
    adopt_intake_draft,
    create_intake_draft,
    update_intake_draft,
)
from app.work_items.service import clarify_raw_intake
from app.work_items.specs import (
    ExecutableSpecSetResponse,
    ExecutableSpecSetReplaceRequest,
    ManualSpecVerificationRequest,
    list_specs_for_work_item,
)
from app.work_items.spec_commands import (
    SpecMutationConflict,
    confirm_manual_spec,
    read_executable_specs,
    replace_executable_specs,
)
from app.work_items.intake import (
    build_intake_draft,
    import_failure_dict,
    persist_import,
    persist_intake,
    validate_import_items,
)
from app.work_items.status import (
    BatchStatusTransitionRejected,
    WorkItemStatusConflict,
    WorkItemStatusNotFound,
    WorkItemStatusRejected,
    change_work_item_status,
    change_work_items_status,
)
from app.work_items.queries import attach_sprint_info, tree_work_items_query
from app.work_items.operations import BulkEditRejected, bulk_edit_work_items
from app.workflows.statuses import list_project_statuses, status_category_for

router = APIRouter(prefix="/work-items", tags=["统一事项池"])


@router.get("/", response_model=list[WorkItemResponse])
async def list_work_items(
    portfolio_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    status_filter: str | None = Query(None, alias="status"),
    type_filter: str | None = Query(None, alias="type"),
    owner_id: uuid.UUID | None = None,
    # JR-M03: comma-separated label names, case-insensitive; an item matches
    # when it carries ANY of them.
    labels: str | None = Query(None, description="按标签筛选（逗号分隔，命中任一即返回）"),
    limit: int = Query(100, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id:
        await ensure_project_permission(
            db, current_user, project_id,
            PermissionResource.work_items, PermissionAction.view,
        )
    result = await db.execute(
        visible_work_items_query(
            WorkItemPrincipal.from_request(current_user),
            portfolio_id=portfolio_id,
            team_id=team_id,
            project_id=project_id,
            status_filter=status_filter,
            type_filter=type_filter,
            owner_id=owner_id,
            label_filter=labels.split(",") if labels else None,
            limit=limit,
        )
    )
    return await _with_sprint(db, list(result.scalars().all()))


@router.post("/", response_model=WorkItemResponse, status_code=status.HTTP_201_CREATED)
async def create_work_item(
    data: WorkItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await _with_sprint(
        db,
        await commands.create_work_item(
            db,
            WorkItemPrincipal.from_request(current_user),
            data,
            entrypoint="http",
        ),
    )


@router.post("/intake", response_model=IntakeResponse, status_code=status.HTTP_201_CREATED, deprecated=True)
async def intake_work_item(
    data: IntakeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    """旧直接入池端点（已弃用，D18 阶段迁移）：请优先改用可审阅草稿流 POST /work-items/intake/drafts 及 POST /work-items/intake/drafts/{id}/adopt。"""
    if data.project_id:
        await ensure_project_permission(
            db, current_user, data.project_id,
            PermissionResource.work_items, PermissionAction.create,
        )
        from app.ai.features import ensure_ai_feature_enabled

        await ensure_ai_feature_enabled(db, data.project_id, "requirement.create")
    suggestion = await clarify_raw_intake(ai_service, data.raw_text)
    work_item, intake = await persist_intake(
        db,
        draft=build_intake_draft(data.raw_text, suggestion),
        suggestion=suggestion,
        source_type=data.source_type.value,
        source_url=data.source_url,
        source_reference=data.source_reference,
        created_by_id=current_user.id,
        portfolio_id=data.portfolio_id,
        team_id=data.team_id,
        project_id=data.project_id,
    )
    return IntakeResponse(
        intake_id=intake.id,
        work_item=WorkItemResponse.model_validate(work_item),
        ai_suggestion=suggestion,
    )


@router.post(
    "/intake/drafts",
    response_model=AIDraftResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_intake_preview_draft(
    data: IntakeDraftCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    """持久化 AI 整理预览为可采纳草稿（不创建正式事项）。"""
    from app.core.permissions import ensure_project_permission
    from app.models.permission import PermissionAction, PermissionResource

    principal = WorkItemPrincipal.from_request(current_user)
    principal._ensure_scope_allows_project(data.project_id)
    if data.project_id:
        await ensure_project_permission(
            db, current_user, data.project_id,
            PermissionResource.work_items, PermissionAction.create,
        )
        from app.ai.features import ensure_ai_feature_enabled

        await ensure_ai_feature_enabled(db, data.project_id, "requirement.create")
    source_work_item = None
    if data.source_work_item_id is not None:
        source_work_item = await get_visible_work_item(
            db, principal, data.source_work_item_id, PermissionAction.view
        )
        if source_work_item.project_id != data.project_id:
            raise HTTPException(status_code=422, detail="来源事项与草稿项目不一致")

    from app.ai.agents.po_agent import analyze_requirement
    from app.ai.providers.base import (
        AIUsageContext,
        as_explicit_ai_error,
        bind_usage_context,
    )

    draft_id = uuid.uuid4()
    provider = getattr(ai_service, "provider", None)
    if provider is not None:
        provider = bind_usage_context(
            provider,
            AIUsageContext(
                project_id=data.project_id,
                user_id=current_user.id,
                task_type="intake_draft",
                feature_id="requirement.create",
                model_name=getattr(provider, "model", None),
                subject_id=str(draft_id),
                draft_id=draft_id,
                work_item_id=(
                    source_work_item.id if source_work_item is not None else None
                ),
                prompt_version="intake.po_draft.v1",
            ),
        )
    try:
        po = (
            await analyze_requirement(data.raw_text, provider=provider)
        ).to_dict()
    except Exception as exc:
        # R6-F01: a model error/empty/unusable answer is reported explicitly
        # (502/503) and no draft row is written.
        mapped = as_explicit_ai_error(exc)
        if mapped is exc:
            raise
        raise mapped from exc
    suggestion = {
        "title": po.get("title"),
        "description": po.get("description"),
        "type": po.get("type"),
        "priority": po.get("priority"),
        "acceptance_criteria": po.get("acceptance_criteria"),
    }
    po["executable_specs"] = [
        {
            **rule,
            "rule_id": str(rule.get("rule_id") or uuid.uuid4()),
            "verification_method": "manual",
            "auto_verifiable": False,
        }
        for rule in po.get("executable_specs", [])
    ]
    po["degraded"] = po.get("mode") == "heuristic"
    if source_work_item is not None:
        po["source_rules"] = [
            {
                "rule_id": str(rule.rule_id),
                "rule_version": rule.rule_version,
                "content_hash": rule.content_hash,
                "given_clause": rule.given_clause,
                "when_clause": rule.when_clause,
                "then_clause": rule.then_clause,
                "assertion_type": rule.assertion_type,
                "assertion_payload": rule.assertion_payload,
                "verification_method": rule.verification_method,
                "status": rule.status,
            }
            for rule in await list_specs_for_work_item(db, source_work_item.id)
        ]
    draft = await create_intake_draft(
        db,
        principal,
        project_id=data.project_id,
        raw_text=data.raw_text,
        source_type=data.source_type.value,
        source_url=data.source_url,
        source_reference=data.source_reference,
        suggestion=suggestion,
        po_draft=po,
        source_work_item=source_work_item,
        draft_id=draft_id,
        ai_generation_mode=po.get("mode", "heuristic"),
        ai_generation_model=getattr(provider, "model", None),
    )
    return AIDraftResponse.model_validate(draft)


@router.post(
    "/intake/drafts/batch",
    response_model=list[AIDraftResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_intake_preview_draft_batch(
    data: IntakeDraftBatchCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    """Generate a bounded set of persisted intake drafts for quick creation."""
    principal = WorkItemPrincipal.from_request(current_user)
    principal._ensure_scope_allows_project(data.project_id)
    await ensure_project_permission(
        db, current_user, data.project_id,
        PermissionResource.work_items, PermissionAction.create,
    )
    from app.ai.features import ensure_ai_feature_enabled
    from app.ai.providers.base import AIUsageContext, bind_usage_context

    await ensure_ai_feature_enabled(db, data.project_id, "requirement.create")
    batch_id = uuid.uuid4()
    raw_provider = getattr(ai_service, "provider", None)
    if raw_provider is None:
        raise HTTPException(status_code=503, detail="AI provider is unavailable")
    usage_context = AIUsageContext(
            project_id=data.project_id,
            user_id=current_user.id,
            task_type="intake_draft",
            feature_id="requirement.create",
            model_name=getattr(raw_provider, "model", None),
            subject_id=f"batch:{batch_id}",
            prompt_version=REQUIREMENT_PARSE_VERSION,
        )
    provider = bind_usage_context(raw_provider, usage_context)
    async def before_repair():
        await ensure_ai_feature_enabled(db, data.project_id, "requirement.create")
        await ensure_project_permission(db, current_user, data.project_id, PermissionResource.work_items, PermissionAction.create)
    generated = await AIService(provider=provider, usage_context=usage_context).parse_requirements(
        data.raw_text,
        source=f"source_type={data.source_type.value}; source_reference={data.source_reference or ''}",
        before_repair=before_repair,
    )
    requirements = generated.get("requirements")
    if not isinstance(requirements, list) or not requirements or len(requirements) > 20:
        raise HTTPException(
            status_code=502,
            detail={"code": "ai_invalid_draft_response", "message": "模型未返回 1 至 20 条可审阅事项草稿"},
        )
    drafts = []
    for candidate in requirements:
        if not isinstance(candidate, dict):
            raise HTTPException(status_code=502, detail={"code": "ai_invalid_draft_response"})
        title = candidate.get("title")
        description = candidate.get("description")
        if not isinstance(title, str) or not title.strip() or not isinstance(description, str):
            raise HTTPException(status_code=502, detail={"code": "ai_invalid_draft_response"})
        item_type = str(candidate.get("type") or "task").lower()
        item_type = {"feature": "requirement", "enhancement": "change"}.get(item_type, item_type)
        if item_type not in {value.value for value in WorkItemType}:
            item_type = "task"
        priority = str(candidate.get("priority") or "medium").lower()
        if priority not in {"critical", "high", "medium", "low"}:
            priority = "medium"
        questions = candidate.get("clarification_questions", [])
        if not isinstance(questions, list):
            questions = []
        suggestion = {
            "title": title.strip(),
            "description": description,
            "type": item_type,
            "priority": priority,
            "acceptance_criteria": candidate.get("acceptance_criteria"),
            "labels": candidate.get("labels", []) if isinstance(candidate.get("labels"), list) else [],
            "component_suggestions": candidate.get("component_suggestions", []) if isinstance(candidate.get("component_suggestions"), list) else [],
            "parent_suggestion": candidate.get("parent_suggestion"),
            "reason": candidate.get("reason"),
            **({"provenance": candidate["provenance"]} if "provenance" in candidate else {}),
        }
        po_draft = {
            **suggestion,
            "intent_summary": description,
            "clarification_questions": [str(question) for question in questions],
            "scope": [],
            "non_goals": [],
            "edge_cases": [],
            "executable_specs": [],
            "mode": "llm",
        }
        draft = await create_intake_draft(
            db,
            principal,
            project_id=data.project_id,
            raw_text=data.raw_text,
            source_type=data.source_type.value,
            source_url=data.source_url,
            source_reference=data.source_reference,
            suggestion=suggestion,
            po_draft=po_draft,
            ai_generation_mode="llm",
            ai_generation_model=getattr(raw_provider, "model", None),
            prompt_version=REQUIREMENT_PARSE_VERSION,
        )
        drafts.append(AIDraftResponse.model_validate(draft))
    return drafts


@router.post("/intake/drafts/batch/adopt", response_model=list[WorkItemResponse])
async def adopt_intake_preview_draft_batch(
    data: IntakeDraftBatchAdoptRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Adopt selected intake drafts in one request transaction, all or none."""
    from app.models.ai_draft import AIDraft

    draft_ids = [item.draft_id for item in data.items]
    drafts = list((await db.scalars(
        select(AIDraft).where(AIDraft.id.in_(draft_ids), AIDraft.kind == "intake")
    )).all())
    by_id = {draft.id: draft for draft in drafts}
    if len(by_id) != len(draft_ids):
        raise HTTPException(status_code=404, detail="一个或多个草稿不存在")
    if len({draft.project_id for draft in drafts}) != 1:
        raise HTTPException(status_code=422, detail="批量采纳的草稿必须属于同一项目")
    principal = WorkItemPrincipal.from_request(current_user)
    created_ids: list[uuid.UUID] = []
    for item in data.items:
        result = await adopt_intake_draft(
            db,
            principal,
            item.draft_id,
            AIDraftDecisionRequest(
                decision="accept",
                expected_revision=item.expected_revision,
                operation_id=item.operation_id,
            ),
        )
        if result.get("work_item_id") is None:
            raise HTTPException(status_code=409, detail="批量采纳中有草稿未创建事项")
        created_ids.append(uuid.UUID(result["work_item_id"]))
    items = {
        item.id: item
        for item in (await db.scalars(select(WorkItem).where(WorkItem.id.in_(created_ids)))).all()
    }
    return [WorkItemResponse.model_validate(items[item_id]) for item_id in created_ids]


@router.post("/{work_item_id}/ai/refinement-drafts", response_model=AIDraftResponse)
async def create_requirement_refinement_draft(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    principal = WorkItemPrincipal.from_request(current_user)
    item = await get_visible_work_item(db, principal, work_item_id, PermissionAction.view)
    if item.project_id is None:
        raise HTTPException(status_code=422, detail="AI 需求草稿需要项目内事项")
    from app.ai.features import ensure_ai_feature_enabled
    from app.ai.providers.base import AIUsageContext, bind_usage_context
    from app.work_items.ai_requirement_drafts import create_refinement_draft

    await ensure_ai_feature_enabled(db, item.project_id, "requirement.refine")
    model = getattr(ai_service.provider, "model", None)
    context = AIUsageContext(
        project_id=item.project_id,
        user_id=current_user.id,
        task_type="requirement_refinement",
        feature_id="requirement.refine",
        model_name=model,
        subject_id=str(item.id),
        work_item_id=item.id,
        prompt_version=REQUIREMENT_REFINE_VERSION,
    )
    provider = bind_usage_context(ai_service.provider, context)
    scoped_service = AIService(provider=provider, usage_context=context)
    draft = await create_refinement_draft(
        db, principal, item.id, ai_service=scoped_service, generation_model=model,
    )
    return AIDraftResponse.model_validate(draft)


@router.put("/ai-drafts/{draft_id}/refinement", response_model=AIDraftResponse)
async def review_requirement_refinement_draft(
    draft_id: uuid.UUID,
    data: RequirementRefinementUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.work_items.ai_requirement_drafts import update_refinement_draft

    draft = await update_refinement_draft(
        db, WorkItemPrincipal.from_request(current_user), draft_id, data,
    )
    return AIDraftResponse.model_validate(draft)


@router.post("/ai-drafts/{draft_id}/refinement/decision")
async def decide_requirement_refinement_draft(
    draft_id: uuid.UUID,
    data: AIDraftDecisionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.work_items.ai_requirement_drafts import adopt_refinement_draft

    result = await adopt_refinement_draft(
        db, WorkItemPrincipal.from_request(current_user), draft_id, data,
    )
    item = await db.get(WorkItem, uuid.UUID(result["work_item_id"]))
    return {"result": result, "work_item": WorkItemResponse.model_validate(item) if item else None}


@router.post("/{work_item_id}/ai/triage-drafts", response_model=AIDraftResponse)
async def create_work_item_triage_draft(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    principal = WorkItemPrincipal.from_request(current_user)
    item = await get_visible_work_item(db, principal, work_item_id, PermissionAction.edit)
    if item.project_id is None:
        raise HTTPException(status_code=422, detail="事项分诊需要项目内事项")
    from app.ai.features import ensure_ai_feature_enabled
    from app.ai.providers.base import AIUsageContext, bind_usage_context
    from app.work_items.ai_triage_drafts import create_triage_draft

    await ensure_ai_feature_enabled(db, item.project_id, "work_item.triage")
    model = getattr(ai_service.provider, "model", None)
    context = AIUsageContext(
        project_id=item.project_id,
        user_id=current_user.id,
        task_type="work_item_triage",
        feature_id="work_item.triage",
        model_name=model,
        subject_id=str(item.id),
        work_item_id=item.id,
        prompt_version="work-item-triage.v1",
    )
    provider = bind_usage_context(ai_service.provider, context)
    scoped_service = AIService(provider=provider, usage_context=context)
    draft = await create_triage_draft(
        db, principal, item.id, ai_service=scoped_service, generation_model=model,
    )
    return AIDraftResponse.model_validate(draft)


@router.put("/ai-drafts/{draft_id}/triage", response_model=AIDraftResponse)
async def review_work_item_triage_draft(
    draft_id: uuid.UUID,
    data: TriageReviewUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.work_items.ai_triage_drafts import update_triage_draft

    draft = await update_triage_draft(
        db, WorkItemPrincipal.from_request(current_user), draft_id, data,
    )
    return AIDraftResponse.model_validate(draft)


@router.post("/ai-drafts/{draft_id}/triage/decision")
async def decide_work_item_triage_draft(
    draft_id: uuid.UUID,
    data: AIDraftDecisionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.work_items.ai_triage_drafts import decide_triage_draft

    result = await decide_triage_draft(
        db, WorkItemPrincipal.from_request(current_user), draft_id, data,
    )
    item = await db.get(WorkItem, uuid.UUID(result["work_item_id"]))
    return {"result": result, "work_item": WorkItemResponse.model_validate(item) if item else None}


@router.post("/{work_item_id}/ai/decomposition-drafts", response_model=AIDraftResponse)
async def create_work_item_decomposition_draft(
    work_item_id: uuid.UUID,
    data: AIDecompositionGenerateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    principal = WorkItemPrincipal.from_request(current_user)
    item = await get_visible_work_item(db, principal, work_item_id, PermissionAction.view)
    if item.project_id is None:
        raise HTTPException(status_code=422, detail="AI 子项草稿需要项目内事项")
    from app.ai.features import ensure_ai_feature_enabled
    from app.ai.providers.base import AIUsageContext, bind_usage_context
    from app.work_items.ai_requirement_drafts import create_decomposition_draft

    await ensure_ai_feature_enabled(db, item.project_id, "requirement.decompose")
    model = getattr(ai_service.provider, "model", None)
    context = AIUsageContext(
        project_id=item.project_id,
        user_id=current_user.id,
        task_type="work_item_decomposition",
        feature_id="requirement.decompose",
        model_name=model,
        subject_id=str(item.id),
        work_item_id=item.id,
        prompt_version=(REQUIREMENT_DECOMPOSE_VERSION if data.mode == "children" else "requirement.acceptance-items.v1"),
    )
    provider = bind_usage_context(ai_service.provider, context)
    scoped_service = AIService(provider=provider, usage_context=context)
    draft = await create_decomposition_draft(
        db,
        principal,
        item.id,
        ai_service=scoped_service,
        generation_model=model,
        mode=data.mode,
    )
    return AIDraftResponse.model_validate(draft)


@router.put("/ai-drafts/{draft_id}/decomposition", response_model=AIDraftResponse)
async def review_work_item_decomposition_draft(
    draft_id: uuid.UUID,
    data: DecompositionReviewUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.work_items.ai_requirement_drafts import update_decomposition_draft

    draft = await update_decomposition_draft(
        db, WorkItemPrincipal.from_request(current_user), draft_id, data,
    )
    return AIDraftResponse.model_validate(draft)


@router.put("/ai-drafts/{draft_id}/acceptance", response_model=AIDraftResponse)
async def review_acceptance_checklist_draft(
    draft_id: uuid.UUID,
    data: AcceptanceChecklistReviewUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.work_items.ai_requirement_drafts import update_acceptance_draft

    draft = await update_acceptance_draft(
        db, WorkItemPrincipal.from_request(current_user), draft_id, data,
    )
    return AIDraftResponse.model_validate(draft)


@router.post("/ai-drafts/{draft_id}/decomposition/decision")
async def decide_work_item_decomposition_draft(
    draft_id: uuid.UUID,
    data: AIDraftDecisionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.work_items.ai_requirement_drafts import adopt_decomposition_draft

    result = await adopt_decomposition_draft(
        db, WorkItemPrincipal.from_request(current_user), draft_id, data,
    )
    created_ids = [
        uuid.UUID(row["id"] if isinstance(row, dict) else row)
        for row in result.get("created", [])
    ]
    created_rows = (
        list((await db.scalars(select(WorkItem).where(WorkItem.id.in_(created_ids)))).all())
        if created_ids else []
    )
    created_by_id = {item.id: item for item in created_rows}
    created = [created_by_id[item_id] for item_id in created_ids if item_id in created_by_id]
    return {
        "result": result,
        "work_items": [WorkItemResponse.model_validate(item) for item in created],
    }


@router.get("/intake/drafts", response_model=list[AIDraftResponse])
async def list_intake_preview_drafts(
    project_id: uuid.UUID | None = None,
    pending_only: bool = True,
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """待处理的 Intake 草稿（可回到审阅）。"""
    from app.work_items.intake_draft import list_intake_drafts as _list_drafts

    return await _list_drafts(
        db,
        WorkItemPrincipal.from_request(current_user),
        project_id=project_id,
        pending_only=pending_only,
        limit=limit,
    )


@router.get("/intake/drafts/{draft_id}", response_model=AIDraftResponse)
async def get_intake_preview_draft(
    draft_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.work_items.intake_draft import get_intake_draft as _get_draft

    return await _get_draft(db, WorkItemPrincipal.from_request(current_user), draft_id)


@router.put("/intake/drafts/{draft_id}", response_model=AIDraftResponse)
async def review_intake_preview_draft(
    draft_id: uuid.UUID,
    data: IntakeDraftReviewUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Save a complete reviewed snapshot; draft revision guards concurrent editors."""
    return await update_intake_draft(
        db,
        WorkItemPrincipal.from_request(current_user),
        draft_id,
        data,
    )


@router.post("/intake/drafts/{draft_id}/adopt", response_model=WorkItemResponse)
async def adopt_intake_preview_draft(
    draft_id: uuid.UUID,
    data: IntakeDraftAdoptRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """采纳已审阅的 Intake 草稿：直接使用已审阅版本创建正式事项。"""
    from fastapi import HTTPException as _HTTPException

    try:
        work_item = await adopt_intake_draft(
            db,
            WorkItemPrincipal.from_request(current_user),
            draft_id,
            AIDraftDecisionRequest(
                decision="accept",
                expected_revision=data.expected_revision,
                operation_id=data.operation_id,
            ),
        )
    except _HTTPException:
        raise
    refreshed = await db.get(WorkItem, uuid.UUID(work_item["work_item_id"]))
    if refreshed is None:
        raise _HTTPException(status_code=500, detail="事项创建失败")
    await db.refresh(refreshed)
    return refreshed


@router.post("/intake/preview", response_model=IntakePreviewResponse)
async def preview_work_item_intake(
    data: IntakeCreate,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    suggestion = await clarify_raw_intake(ai_service, data.raw_text)
    return IntakePreviewResponse(ai_suggestion=suggestion)


@router.post("/import", response_model=IntakeImportResponse)
async def import_work_items(
    data: IntakeImportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if data.project_id:
        await ensure_project_permission(
            db, current_user, data.project_id,
            PermissionResource.work_items, PermissionAction.create,
        )
    drafts, failures = validate_import_items(
        [(item.raw_text, item.source_reference) for item in data.items]
    )
    created = await persist_import(
        db,
        drafts=drafts,
        source_type=data.source_type.value,
        created_by_id=current_user.id,
        portfolio_id=data.portfolio_id,
        team_id=data.team_id,
        project_id=data.project_id,
    )
    return IntakeImportResponse(
        created=[WorkItemResponse.model_validate(work_item) for work_item in created],
        failed=[IntakeImportFailure(**import_failure_dict(failure)) for failure in failures],
    )


_BOARD_COLUMN_ORDER = ("todo", "in_progress", "in_review", "done")
_BOARD_COLUMN_LABELS = {
    "todo": "待办",
    "in_progress": "进行中",
    "in_review": "评审中",
    "done": "已完成",
}
_DONE_STATUSES = ("done", "closed")


@router.get("/board", response_model=ProjectBoardResponse)
async def get_project_board(
    project: str = Query(..., description="项目 key"),
    view: str = Query(
        "auto",
        pattern="^(auto|backlog)$",
        description="auto=有进行中迭代时显示迭代事项；backlog=始终显示待办池",
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-U03: kanban board data — active sprint items, else project backlog.

    JR-U04: ``view=backlog`` always returns the project backlog (unfinished
    items that belong to no planning/active sprint), regardless of whether an
    active sprint exists.
    """

    proj = await db.scalar(select(Project).where(Project.key == project))
    if proj is None:
        raise HTTPException(status_code=404, detail=f"未找到项目 {project}")
    await ensure_project_permission(
        db, current_user, proj.id,
        PermissionResource.work_items, PermissionAction.view, project=proj,
    )

    sprint = None
    if view == "auto":
        sprint = await db.scalar(
            select(Sprint)
            .where(Sprint.project_id == proj.id, Sprint.status == SprintStatus.active)
            .order_by(Sprint.created_at.desc(), Sprint.id.desc())
        )
    if sprint is not None:
        mode = "sprint"
        stmt = (
            select(WorkItem)
            .join(SprintItem, SprintItem.work_item_id == WorkItem.id)
            .where(SprintItem.sprint_id == sprint.id)
            .order_by(WorkItem.rank.asc().nulls_last(), WorkItem.created_at.asc())
        )
    else:
        mode = "backlog"
        # JR-U04: exclude items already planned into a planning/active sprint.
        planned = (
            select(SprintItem.work_item_id)
            .join(Sprint, Sprint.id == SprintItem.sprint_id)
            .where(
                Sprint.project_id == proj.id,
                Sprint.status.in_((SprintStatus.planning, SprintStatus.active)),
            )
        )
        stmt = (
            select(WorkItem)
            .where(
                WorkItem.project_id == proj.id,
                # Preserve the established backlog behavior for the two
                # built-in terminal states. Project-defined done states stay
                # visible so users can see and configure their board mapping.
                WorkItem.status.notin_(statuses_in_category("done")),
                WorkItem.id.not_in(planned),
            )
            .order_by(WorkItem.rank.asc().nulls_last(), WorkItem.created_at.asc())
        )
    result = await db.execute(stmt)
    items = list(result.scalars().all())
    responses = [WorkItemResponse.model_validate(item) for item in items]
    await attach_sprint_info(db, responses)

    board = await db.scalar(
        select(KanbanBoard)
        .where(KanbanBoard.project_id == proj.id, KanbanBoard.is_active.is_(True))
        .order_by(KanbanBoard.created_at, KanbanBoard.id)
    )
    configured_columns: list[tuple[str, str, list[str], int | None]] = []
    if board is not None:
        kanban_columns = list(
            (
                await db.scalars(
                    select(KanbanColumn)
                    .where(KanbanColumn.board_id == board.id)
                    .order_by(KanbanColumn.sort_order, KanbanColumn.created_at)
                )
            ).all()
        )
        for column in kanban_columns:
            column_statuses = list(column.statuses or [column.status_key])
            default_key = {
                "needs_triage": "todo",
                "in_progress": "in_progress",
                "needs_validation": "in_review",
                "done": "done",
            }.get(column.status_key)
            configured_columns.append(
                (
                    default_key or str(column.id),
                    column.name,
                    column_statuses,
                    column.wip_limit,
                )
            )
    if not configured_columns:
        statuses_by_column: dict[str, list[str]] = {}
        for status_value, bucket in SPRINT_BOARD_BUCKETS.items():
            statuses_by_column.setdefault(bucket, []).append(status_value)
        configured_columns = [
            (
                bucket,
                _BOARD_COLUMN_LABELS[bucket],
                statuses_by_column.get(bucket, []),
                max(
                    (
                        DEFAULT_WIP_LIMITS.get(s, 0)
                        for s in statuses_by_column.get(bucket, [])
                    ),
                    default=0,
                )
                or None,
            )
            for bucket in _BOARD_COLUMN_ORDER
        ]
    columns = [
        BoardColumn(key=key, label=label, statuses=statuses, wip_limit=wip_limit)
        for key, label, statuses, wip_limit in configured_columns
    ]
    mapped_statuses = {status_key for column in columns for status_key in column.statuses}
    project_statuses = await list_project_statuses(db, proj.id)
    unmapped_statuses = [
        {"key": row.key, "name": row.name}
        for row in project_statuses
        if row.is_active and row.key not in mapped_statuses
    ]

    parent_ids = {item.parent_id for item in items if item.parent_id is not None}
    epic_titles: dict[str, str] = {}
    if parent_ids:
        rows = await db.execute(
            select(WorkItem.id, WorkItem.title).where(
                WorkItem.id.in_(parent_ids),
                WorkItem.type == WorkItemType.epic,
            )
        )
        epic_titles = {str(eid): title for eid, title in rows.all()}

    owner_ids = {item.owner_id for item in items if item.owner_id is not None}
    users: dict[str, str] = {}
    if owner_ids:
        rows = await db.execute(select(User.id, User.username).where(User.id.in_(owner_ids)))
        users = {str(uid): name for uid, name in rows.all()}

    return ProjectBoardResponse(
        project_id=proj.id,
        project_key=proj.key,
        mode=mode,
        sprint=ProjectBoardSprint(id=sprint.id, name=sprint.name) if sprint is not None else None,
        columns=columns,
        unmapped_statuses=unmapped_statuses,
        items=responses,
        epic_titles=epic_titles,
        users=users,
    )


@router.get("/by-key/{key}", response_model=WorkItemResponse)
async def get_work_item_by_key(
    key: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-M01: resolve ``PROJ-N`` (canonical or a pre-move alias) to its item."""

    work_item = await resolve_work_item_key(db, key)
    if work_item is None:
        raise HTTPException(status_code=404, detail=f"未找到事项 {key}")
    await ensure_work_item_access(
        db, WorkItemPrincipal.from_request(current_user), work_item
    )
    return await _with_sprint(db, work_item)


@router.get("/{work_item_id}", response_model=WorkItemResponse)
async def get_work_item(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = await get_visible_work_item(
        db, WorkItemPrincipal.from_request(current_user), work_item_id
    )
    return await _with_sprint(db, item)


async def _with_sprint(db: AsyncSession, value: object) -> object:
    """JR-M09: fill response.sprint (planning/active membership) for ORM
    items, serialized responses, or lists of either."""

    def _as_response(item: object) -> WorkItemResponse:
        if isinstance(item, WorkItemResponse):
            return item
        return WorkItemResponse.model_validate(item)

    if value is None:
        return value
    if isinstance(value, list):
        return await attach_sprint_info(db, [_as_response(i) for i in value])
    return await attach_sprint_info(db, _as_response(value))


@router.get("/{work_item_id}/specs", response_model=ExecutableSpecSetResponse)
async def get_work_item_specs(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Read the versioned rules and the legacy acceptance text together."""
    try:
        return await read_executable_specs(
            db, WorkItemPrincipal.from_request(current_user), work_item_id
        )
    except WorkItemStatusNotFound as exc:
        raise HTTPException(status_code=404, detail="事项不存在") from exc


@router.put(
    "/{work_item_id}/specs",
    response_model=ExecutableSpecSetResponse,
    responses={409: {"description": "事项或规约版本冲突"}},
)
async def replace_work_item_specs(
    work_item_id: uuid.UUID,
    data: ExecutableSpecSetReplaceRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return await replace_executable_specs(
            db,
            WorkItemPrincipal.from_request(current_user),
            work_item_id,
            data,
            entrypoint="http",
        )
    except SpecMutationConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except WorkItemStatusConflict as exc:
        raise HTTPException(
            status_code=409, detail="事项或规约版本已更新，请刷新后重试"
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/{work_item_id}/specs/{rule_id}/verification",
    response_model=ExecutableSpecSetResponse,
    responses={409: {"description": "事项或规约版本冲突"}},
)
async def confirm_work_item_spec(
    work_item_id: uuid.UUID,
    rule_id: uuid.UUID,
    data: ManualSpecVerificationRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return await confirm_manual_spec(
            db,
            WorkItemPrincipal.from_request(current_user),
            work_item_id,
            rule_id,
            data,
            entrypoint="http",
        )
    except SpecMutationConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except WorkItemStatusConflict as exc:
        raise HTTPException(
            status_code=409, detail="事项或规约版本已更新，请刷新后重试"
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/{work_item_id}", response_model=WorkItemResponse)
async def update_work_item(
    work_item_id: uuid.UUID,
    data: WorkItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return await _with_sprint(
            db,
            await commands.update_work_item(
                db,
                WorkItemPrincipal.from_request(current_user),
                work_item_id,
                data,
                entrypoint="http",
            ),
        )
    except WorkItemStatusRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except WorkItemStatusConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="事项已被其他人更新，请刷新后重试",
        ) from exc
    except WorkItemStatusNotFound as exc:
        raise HTTPException(status_code=404, detail="事项不存在") from exc


@router.get("/{work_item_id}/coding-agent-runs", response_model=list[dict])
async def list_work_item_code_agent_runs(
    work_item_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """工作项关联的 coding agent 运行（交付证据链）。"""
    result = await db.execute(select(WorkItem).where(WorkItem.id == work_item_id))
    work_item = result.scalar_one_or_none()
    if not work_item:
        raise HTTPException(status_code=404, detail="事项不存在")
    if work_item.project_id:
        await ensure_project_permission(
            db, current_user, work_item.project_id,
            PermissionResource.work_items, PermissionAction.view,
        )
    runs = await db.execute(
        select(CodingAgentRun)
        .where(CodingAgentRun.work_item_id == work_item_id)
        .order_by(CodingAgentRun.created_at.desc())
        .limit(limit)
    )
    return [
        {
            "id": str(r.id), "agent_name": r.agent_name, "status": r.status,
            "work_item_id": str(r.work_item_id) if r.work_item_id else None,
            "summary": r.summary,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        }
        for r in runs.scalars().all()
    ]


@router.post("/{work_item_id}/rank", response_model=WorkItemResponse)
async def rank_work_item(
    work_item_id: uuid.UUID,
    data: WorkItemRankRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-M04: place the item between two neighbours via fractional rank."""

    try:
        return await _with_sprint(
            db,
            await commands.rank_work_item(
                db,
                WorkItemPrincipal.from_request(current_user),
                work_item_id,
                before_id=data.before_id,
                after_id=data.after_id,
                expected_revision=data.expected_revision,
                entrypoint="http",
            ),
        )
    except WorkItemStatusRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except WorkItemStatusConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="事项已被其他人更新，请刷新后重试",
        ) from exc
    except WorkItemStatusNotFound as exc:
        raise HTTPException(status_code=404, detail="排序参照事项不存在") from exc


@router.get(
    "/{work_item_id}/transitions", response_model=WorkItemTransitionsResponse
)
async def list_work_item_transitions(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-W01: targets the current user can reach from the item's status."""

    from app.work_items.transitions import allowed_transitions

    item = await get_visible_work_item(
        db, WorkItemPrincipal.from_request(current_user), work_item_id
    )
    return WorkItemTransitionsResponse(
        work_item_id=item.id,
        current_status=item.status,
        current_category=await status_category_for(db, item.project_id, item.status),
        transitions=[
            WorkItemTransitionTarget(**target)
            for target in await allowed_transitions(db, current_user, item)
        ],
    )


@router.patch("/{work_item_id}/status", response_model=WorkItemResponse)
async def update_work_item_status(
    work_item_id: uuid.UUID,
    data: WorkItemStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return await _with_sprint(
            db,
            await change_work_item_status(
                db,
                current_user,
                work_item_id,
                getattr(data.status, "value", data.status),
                expected_revision=data.expected_revision,
            ),
        )
    except WorkItemStatusRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except WorkItemStatusConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="事项已被其他人更新，请刷新后重试",
        ) from exc
    except WorkItemStatusNotFound as exc:
        raise HTTPException(status_code=404, detail="事项不存在") from exc


# --- Bulk operations ---


_STATUS_BY_BULK_CODE = {
    400: "invalid_request",
    403: "forbidden",
    404: "not_found",
    409: "revision_conflict",
    422: "invalid_association",
}


def _bulk_error_entry(
    item_id: uuid.UUID | None,
    exc: HTTPException
    | WorkItemStatusRejected
    | WorkItemStatusConflict
    | WorkItemStatusNotFound,
) -> dict:
    """Map one item's governed-use-case rejection to the legacy error shape."""
    if isinstance(exc, WorkItemStatusRejected):
        return {"id": str(item_id) if item_id else None, "code": "invalid_transition", "error": str(exc)}
    if isinstance(exc, WorkItemStatusConflict):
        return {
            "id": str(item_id) if item_id else None,
            "code": "revision_conflict",
            "error": "事项已被其他人更新，请刷新后重试",
        }
    if isinstance(exc, WorkItemStatusNotFound):
        return {"id": str(item_id) if item_id else None, "code": "not_found", "error": "事项不存在"}
    if exc.status_code == 404:
        # Load-time misses keep the historical shape without a code.
        return {"id": str(item_id) if item_id else None, "error": str(exc.detail)}
    return {
        "id": str(item_id) if item_id else None,
        "code": _STATUS_BY_BULK_CODE.get(exc.status_code, "invalid_request"),
        "error": str(exc.detail),
    }


async def _bulk_create_items(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    data: BulkOperationRequest,
    errors: list[dict],
) -> list[WorkItem]:
    """Legacy bulk-create: rows run through the governed create use case.

    The request-level project permission keeps failing the whole request with
    403 (legacy behavior); per-row owner/association rules become per-row
    errors instead of silently landing ungoverned items.
    """
    if not data.create:
        return []
    if data.project_id:
        await ensure_project_permission(
            db, principal.user, data.project_id,
            PermissionResource.work_items, PermissionAction.create,
        )
    created: list[WorkItem] = []
    for item in data.create:
        payload = WorkItemCreate(
            title=item.title,
            description=item.description,
            type=item.type,
            priority=item.priority,
            owner_id=item.owner_id,
            parent_id=item.parent_id,
            tags=item.tags,
            portfolio_id=data.portfolio_id,
            team_id=data.team_id,
            project_id=data.project_id,
        )
        try:
            created.append(await commands.create_work_item(db, principal, payload))
        except (
            HTTPException,
            WorkItemStatusRejected,
            WorkItemStatusConflict,
            WorkItemStatusNotFound,
        ) as exc:
            errors.append(_bulk_error_entry(None, exc))
    return created


async def _bulk_update_items(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    data: BulkOperationRequest,
    errors: list[dict],
) -> list[WorkItem]:
    """Legacy bulk-update: rows run through the governed update use case.

    Each row is atomic — a stale revision or rejected transition leaves that
    item's other fields untouched — and rejections become per-row errors in
    the legacy partial-success shape.
    """
    if not data.update:
        return []
    updated: list[WorkItem] = []
    for item in data.update:
        payload = WorkItemUpdate(
            **item.model_dump(exclude={"id"}, exclude_unset=True)
        )
        try:
            updated.append(
                await commands.update_work_item(db, principal, item.id, payload)
            )
        except (
            HTTPException,
            WorkItemStatusRejected,
            WorkItemStatusConflict,
            WorkItemStatusNotFound,
        ) as exc:
            errors.append(_bulk_error_entry(item.id, exc))
    return updated


async def _bulk_delete_items(
    db: AsyncSession,
    current_user: User,
    data: BulkOperationRequest,
    errors: list[dict],
) -> list[uuid.UUID]:
    """Delete the requested items after per-item permission checks."""
    if not data.delete:
        return []
    delete_ids = [item.id for item in data.delete]
    to_delete = {
        wi.id: wi
        for wi in (
            await db.execute(select(WorkItem).where(WorkItem.id.in_(delete_ids)))
        ).scalars().all()
    }
    deleted_ids: list[uuid.UUID] = []
    for item in data.delete:
        work_item = to_delete.get(item.id)
        if not work_item:
            errors.append({"id": str(item.id), "error": "事项不存在"})
            continue
        await _ensure_work_item_permission(db, current_user, work_item, PermissionAction.delete)
        await db.delete(work_item)
        deleted_ids.append(item.id)
    await db.flush()
    return deleted_ids


@router.post("/bulk", response_model=BulkOperationResponse)
async def bulk_operations(
    data: BulkOperationRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    principal = WorkItemPrincipal.from_request(current_user)
    result = BulkOperationResponse()
    errors: list[dict] = []

    created_items = await _bulk_create_items(db, principal, data, errors)
    result.created.extend(WorkItemResponse.model_validate(wi) for wi in created_items)

    updated_items = await _bulk_update_items(db, principal, data, errors)
    result.updated.extend(WorkItemResponse.model_validate(item) for item in updated_items)

    await attach_sprint_info(db, result.created)
    await attach_sprint_info(db, result.updated)

    deleted_ids = await _bulk_delete_items(db, current_user, data, errors)
    result.deleted.extend(deleted_ids)

    result.errors = errors
    return result


@router.put("/bulk/status", response_model=list[WorkItemResponse])
async def bulk_status_update(
    data: BulkStatusUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return await _with_sprint(
            db,
            await change_work_items_status(
                db,
                current_user,
                data.ids,
                getattr(data.status, "value", data.status),
                expected_revisions=data.expected_revisions,
            ),
        )
    except BatchStatusTransitionRejected as exc:
        error_details = [
            {
                "id": str(failure.work_item_id),
                "code": failure.code,
                "reason": failure.reason,
            }
            for failure in exc.failures
        ]
        response_status = (
            status.HTTP_409_CONFLICT
            if exc.has_revision_conflict
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(
            status_code=response_status,
            detail={"errors": error_details},
        ) from exc


@router.post("/bulk/edit", response_model=list[WorkItemResponse])
async def bulk_edit(
    data: BulkEditRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-U07: atomic bulk edit — all items change or none do."""

    try:
        return await _with_sprint(db, await bulk_edit_work_items(db, current_user, data))
    except BulkEditRejected as exc:
        error_details = [
            {
                "id": str(failure.work_item_id),
                "code": failure.code,
                "reason": failure.reason,
            }
            for failure in exc.failures
        ]
        response_status = (
            status.HTTP_409_CONFLICT
            if exc.has_revision_conflict
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(
            status_code=response_status,
            detail={"errors": error_details},
        ) from exc


# --- Sub-task / tree endpoints ---


@router.get("/{work_item_id}/children", response_model=list[WorkItemResponse])
async def get_child_work_items(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    parent = await db.get(WorkItem, work_item_id)
    if not parent:
        raise HTTPException(status_code=404, detail="事项不存在")
    await _ensure_work_item_permission(db, current_user, parent, PermissionAction.view)
    result = await db.execute(
        select(WorkItem)
        .where(WorkItem.parent_id == work_item_id)
        .order_by(WorkItem.created_at.asc())
    )
    return await _with_sprint(db, list(result.scalars().all()))


@router.get("/{work_item_id}/tree", response_model=list[WorkItemResponse])
async def get_work_item_tree(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get the full subtree rooted at the given Work Item."""
    result = await db.execute(tree_work_items_query(work_item_id))
    all_items = list(result.scalars().all())
    if not all_items:
        raise HTTPException(status_code=404, detail="事项不存在")
    root = all_items[0]
    await _ensure_work_item_permission(db, current_user, root, PermissionAction.view)
    return await _with_sprint(db, all_items)


async def _ensure_work_item_permission(
    db: AsyncSession, user: User, work_item: WorkItem, action: PermissionAction
) -> None:
    """Back-compat wrapper; new callers should use access.use cases directly."""
    await ensure_work_item_access(db, WorkItemPrincipal.from_request(user), work_item, action)


# ---------------------------------------------------------------------------
# JR-U01: work item links (blocks / duplicates / relates_to).
# ---------------------------------------------------------------------------


async def _link_brief(db: AsyncSession, item_ids: list[uuid.UUID]) -> dict[uuid.UUID, WorkItem]:
    result = await db.execute(select(WorkItem).where(WorkItem.id.in_(item_ids)))
    return {item.id: item for item in result.scalars().all()}


def _link_response(
    link: WorkItemLink,
    items: dict[uuid.UUID, WorkItem],
    work_item_id: uuid.UUID,
    blocker_done: bool | None = None,
) -> WorkItemLinkResponse:
    source_id, target_id = link.source_id, link.target_id
    link_type = link.link_type
    if link_type == WorkItemLinkType.blocked_by.value:
        source_id, target_id = target_id, source_id
        link_type = WorkItemLinkType.blocks.value
    source = items[source_id]
    target = items[target_id]
    return WorkItemLinkResponse(
        id=link.id,
        link_type=WorkItemLinkType(link_type),
        source_id=source_id,
        target_id=target_id,
        direction="outgoing" if source_id == work_item_id else "incoming",
        source=WorkItemLinkItemBrief.model_validate(source),
        target=WorkItemLinkItemBrief.model_validate(target),
        blocker_done=blocker_done if link_type == WorkItemLinkType.blocks.value else None,
        created_at=link.created_at,
    )


@router.get("/{work_item_id}/links", response_model=list[WorkItemLinkResponse])
async def list_work_item_links(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-U01: every link touching this item, both directions."""
    await get_visible_work_item(
        db, WorkItemPrincipal.from_request(current_user), work_item_id
    )
    result = await db.execute(
        select(WorkItemLink).where(
            (WorkItemLink.source_id == work_item_id)
            | (WorkItemLink.target_id == work_item_id)
        ).order_by(WorkItemLink.created_at.asc())
    )
    links = list(result.scalars().all())
    if not links:
        return []
    item_ids = {link.source_id for link in links} | {link.target_id for link in links}
    items = await _link_brief(db, sorted(item_ids))
    visible_links: list[WorkItemLinkResponse] = []
    principal = WorkItemPrincipal.from_request(current_user)
    for link in links:
        source = items.get(link.source_id)
        target = items.get(link.target_id)
        if source is None or target is None:
            continue
        try:
            await ensure_work_item_access(db, principal, source, PermissionAction.view)
            await ensure_work_item_access(db, principal, target, PermissionAction.view)
        except HTTPException:
            # A link never grants visibility to its other endpoint.
            continue
        source_id = link.target_id if link.link_type == "blocked_by" else link.source_id
        blocker = items.get(source_id)
        category = (
            await status_category_for(db, blocker.project_id, blocker.status)
            if blocker is not None and link.link_type in {"blocks", "blocked_by"}
            else None
        )
        visible_links.append(
            _link_response(
                link,
                items,
                work_item_id,
                blocker_done=(category == "done") if category is not None else None,
            )
        )
    return visible_links


@router.post(
    "/{work_item_id}/links",
    response_model=WorkItemLinkResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_work_item_link(
    work_item_id: uuid.UUID,
    data: WorkItemLinkCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-U01: link this item to another with a typed relation."""
    principal = WorkItemPrincipal.from_request(current_user)
    source = await get_visible_work_item(
        db, principal, work_item_id, PermissionAction.edit
    )
    target = await get_visible_work_item(
        db, principal, data.target_id, PermissionAction.edit
    )
    try:
        link = await create_dependency_link(db, source, target, data.link_type.value)
    except WorkItemLinkScopeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except WorkItemLinkConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await AuditService.log_action(
        db,
        user_id=current_user.id,
        action="work_item.link_add",
        entity_type="work_item",
        entity_id=str(work_item_id),
        changes={
            "link_type": link.link_type,
            "target_id": str(link.target_id),
        },
        actor_type=current_user.actor_type,
    )
    canonical_source = target if link.source_id == target.id else source
    category = (
        await status_category_for(db, canonical_source.project_id, canonical_source.status)
        if link.link_type == WorkItemLinkType.blocks.value
        else None
    )
    return _link_response(
        link,
        {source.id: source, target.id: target},
        work_item_id,
        blocker_done=(category == "done") if category is not None else None,
    )


@router.delete("/{work_item_id}/links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_work_item_link(
    work_item_id: uuid.UUID,
    link_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-U01: remove a link touching this item (either direction)."""
    principal = WorkItemPrincipal.from_request(current_user)
    await get_visible_work_item(db, principal, work_item_id, PermissionAction.edit)
    link = await db.get(WorkItemLink, link_id)
    if link is None or work_item_id not in (link.source_id, link.target_id):
        raise HTTPException(status_code=404, detail="关联不存在")
    source = await db.get(WorkItem, link.source_id)
    target = await db.get(WorkItem, link.target_id)
    if source is None or target is None:
        raise HTTPException(status_code=404, detail="关联不存在")
    await ensure_work_item_access(db, principal, source, PermissionAction.edit)
    await ensure_work_item_access(db, principal, target, PermissionAction.edit)
    await db.delete(link)
    await AuditService.log_action(
        db,
        user_id=current_user.id,
        action="work_item.link_remove",
        entity_type="work_item",
        entity_id=str(work_item_id),
        changes={
            "link_type": link.link_type,
            "other_id": str(
                link.target_id if link.source_id == work_item_id else link.source_id
            ),
        },
        actor_type=current_user.actor_type,
    )
