"""Unified work item router."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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
from app.models.work_item import WorkItem, WorkItemLink, WorkItemLinkType, WorkItemType
from app.audit_logs.service import AuditService
from app.work_items.access import (
    WorkItemPrincipal,
    ensure_work_item_access,
    get_visible_work_item,
    visible_work_items_query,
)
from app.work_items import commands
from app.work_items.keys import resolve_work_item_key
from app.ai.drafts.schemas import (
    AIDraftDecisionRequest,
    AIDraftResponse,
    IntakeDraftReviewUpdate,
)
from app.work_items.schemas import (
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
    suggestion, degraded = await clarify_raw_intake(ai_service, data.raw_text)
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
        degraded=degraded,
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

    if data.project_id:
        await ensure_project_permission(
            db, current_user, data.project_id,
            PermissionResource.work_items, PermissionAction.create,
        )
    principal = WorkItemPrincipal.from_request(current_user)
    source_work_item = None
    if data.source_work_item_id is not None:
        source_work_item = await get_visible_work_item(
            db, principal, data.source_work_item_id, PermissionAction.view
        )
        if source_work_item.project_id != data.project_id:
            raise HTTPException(status_code=422, detail="来源事项与草稿项目不一致")

    from app.ai.agents.po_agent import analyze_requirement
    from app.ai.providers.base import AIUsageContext, bind_usage_context

    draft_id = uuid.uuid4()
    provider = getattr(ai_service, "provider", None)
    if provider is not None:
        provider = bind_usage_context(
            provider,
            AIUsageContext(
                project_id=data.project_id,
                user_id=current_user.id,
                task_type="intake_draft",
                subject_id=str(draft_id),
                draft_id=draft_id,
                work_item_id=(
                    source_work_item.id if source_work_item is not None else None
                ),
                prompt_version="intake.po_draft.v1",
            ),
        )
    po = (await analyze_requirement(data.raw_text, provider=provider)).to_dict()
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
    suggestion, degraded = await clarify_raw_intake(ai_service, data.raw_text)
    return IntakePreviewResponse(ai_suggestion=suggestion, degraded=degraded)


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
                WorkItem.status.notin_(_DONE_STATUSES),
                WorkItem.id.not_in(planned),
            )
            .order_by(WorkItem.rank.asc().nulls_last(), WorkItem.created_at.asc())
        )
    result = await db.execute(stmt)
    items = list(result.scalars().all())
    responses = [WorkItemResponse.model_validate(item) for item in items]
    await attach_sprint_info(db, responses)

    statuses_by_column: dict[str, list[str]] = {}
    for status_value, bucket in SPRINT_BOARD_BUCKETS.items():
        statuses_by_column.setdefault(bucket, []).append(status_value)
    columns = [
        BoardColumn(
            key=bucket,
            label=_BOARD_COLUMN_LABELS[bucket],
            statuses=statuses_by_column.get(bucket, []),
            wip_limit=(
                max(
                    (
                        DEFAULT_WIP_LIMITS.get(s, 0)
                        for s in statuses_by_column.get(bucket, [])
                    ),
                    default=0,
                )
                or None
            ),
        )
        for bucket in _BOARD_COLUMN_ORDER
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

    from app.work_items.categories import status_category
    from app.work_items.transitions import allowed_transitions

    item = await get_visible_work_item(
        db, WorkItemPrincipal.from_request(current_user), work_item_id
    )
    return WorkItemTransitionsResponse(
        work_item_id=item.id,
        current_status=item.status,
        current_category=status_category(item.status),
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
                data.status.value,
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
                data.status.value,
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
) -> WorkItemLinkResponse:
    source = items[link.source_id]
    target = items[link.target_id]
    return WorkItemLinkResponse(
        id=link.id,
        link_type=WorkItemLinkType(link.link_type),
        source_id=link.source_id,
        target_id=link.target_id,
        direction="outgoing" if link.source_id == work_item_id else "incoming",
        source=WorkItemLinkItemBrief.model_validate(source),
        target=WorkItemLinkItemBrief.model_validate(target),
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
    return [_link_response(link, items, work_item_id) for link in links]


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
    source = await get_visible_work_item(db, principal, work_item_id)
    if data.target_id == work_item_id:
        raise HTTPException(status_code=422, detail="事项不能与自身建立关联")
    target = await get_visible_work_item(db, principal, data.target_id)
    duplicate = await db.execute(
        select(WorkItemLink).where(
            WorkItemLink.source_id == work_item_id,
            WorkItemLink.target_id == data.target_id,
            WorkItemLink.link_type == data.link_type.value,
        )
    )
    if duplicate.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="该关联已存在")
    link = WorkItemLink(
        source_id=work_item_id,
        target_id=data.target_id,
        link_type=data.link_type.value,
    )
    db.add(link)
    await db.flush()
    await db.refresh(link)
    await AuditService.log_action(
        db,
        user_id=current_user.id,
        action="work_item.link_add",
        entity_type="work_item",
        entity_id=str(work_item_id),
        changes={
            "link_type": data.link_type.value,
            "target_id": str(data.target_id),
        },
        actor_type=current_user.actor_type,
    )
    return _link_response(link, {source.id: source, target.id: target}, work_item_id)


@router.delete("/{work_item_id}/links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_work_item_link(
    work_item_id: uuid.UUID,
    link_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-U01: remove a link touching this item (either direction)."""
    await get_visible_work_item(
        db, WorkItemPrincipal.from_request(current_user), work_item_id
    )
    link = await db.get(WorkItemLink, link_id)
    if link is None or work_item_id not in (link.source_id, link.target_id):
        raise HTTPException(status_code=404, detail="关联不存在")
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
