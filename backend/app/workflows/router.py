"""Workflow transition router.

Supports project-wide and team-scoped workflows. Each team can customize its
own workflow (transitions + visualization hints) independently. A graph
endpoint returns nodes+edges for the workflow designer UI. The fixed
hardcoded work-item status workflow is seeded as a ``work_item`` template so
teams can adopt and then edit it.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.workflow import WorkflowEntityType, WorkflowTransition
from app.models.workflow_status import WorkflowStatus
from app.work_items.service import invalidate_workflow_transition_cache
from app.workflows.schemas import (
    WorkflowEdge,
    WorkflowGraph,
    WorkflowNode,
    WorkflowTemplateRequest,
    WorkflowTransitionCreate,
    WorkflowTransitionResponse,
    WorkflowTransitionUpdate,
    WorkflowStatusCreate,
    WorkflowStatusResponse,
    WorkflowStatusUpdate,
)
from app.workflows.statuses import (
    STATUS_CATEGORY_NAMES,
    disable_status,
    is_system_status,
    list_project_statuses,
    validate_status_key,
)

router = APIRouter(prefix="/workflows", tags=["工作流管理"])

WORKFLOW_TEMPLATES: dict[WorkflowEntityType, list[dict]] = {
    WorkflowEntityType.requirement: [
        {"name": "提交评审", "from_status": "draft", "to_status": "under_review", "role_required": "member", "guard_description": "需求描述和验收标准已填写"},
        {"name": "批准需求", "from_status": "under_review", "to_status": "approved", "role_required": "admin", "guard_description": "评审意见已处理"},
        {"name": "验证完成", "from_status": "implemented", "to_status": "verified", "role_required": "tester", "guard_description": "关联测试通过"},
    ],
    WorkflowEntityType.issue: [
        {"name": "完成分诊", "from_status": "open", "to_status": "triaged", "role_required": "member", "guard_description": "优先级、负责人和影响范围已确认"},
        {"name": "开始处理", "from_status": "triaged", "to_status": "in_progress", "role_required": "member"},
        {"name": "解决问题", "from_status": "in_review", "to_status": "resolved", "role_required": "tester", "guard_description": "修复验证通过"},
    ],
    WorkflowEntityType.work_item: [
        {"name": "完成评审", "from_status": "needs_triage", "to_status": "needs_review", "role_required": "member", "guard_description": "事项描述与分类已确认"},
        {"name": "进入规划", "from_status": "needs_review", "to_status": "ready_for_planning", "role_required": "member", "guard_description": "评审通过"},
        {"name": "退回分诊", "from_status": "needs_review", "to_status": "needs_triage", "role_required": "admin"},
        {"name": "开始开发", "from_status": "ready_for_planning", "to_status": "in_progress", "role_required": "member"},
        {"name": "提交验证", "from_status": "in_progress", "to_status": "needs_validation", "role_required": "member", "guard_description": "自测通过"},
        {"name": "验证通过", "from_status": "needs_validation", "to_status": "done", "role_required": "tester", "guard_description": "验证通过", "is_terminal": True},
        {"name": "返工", "from_status": "needs_validation", "to_status": "in_progress", "role_required": "member"},
        {"name": "关闭", "from_status": "done", "to_status": "closed", "role_required": "admin", "guard_description": "终态确认", "is_terminal": True},
    ],
    WorkflowEntityType.test_run: [
        {"name": "开始执行", "from_status": "planned", "to_status": "in_progress", "role_required": "tester"},
        {"name": "完成执行", "from_status": "in_progress", "to_status": "completed", "role_required": "tester", "guard_description": "无阻塞结果，失败项已建 Issue", "is_terminal": True},
    ],
    WorkflowEntityType.release: [
        {"name": "进入发布准备", "from_status": "in_progress", "to_status": "ready", "role_required": "admin", "guard_description": "测试运行和审批门禁通过"},
        {"name": "完成发布", "from_status": "ready", "to_status": "released", "role_required": "owner", "guard_description": "发布窗口确认，回滚方案齐备", "is_terminal": True},
    ],
    WorkflowEntityType.approval: [
        {"name": "审批通过", "from_status": "pending", "to_status": "approved", "role_required": "admin", "is_terminal": True},
        {"name": "审批拒绝", "from_status": "pending", "to_status": "rejected", "role_required": "admin", "is_terminal": True},
    ],
}


async def _ensure_owner(
    db: AsyncSession, user: User, project_id: uuid.UUID | None, team_id: uuid.UUID | None
) -> uuid.UUID:
    """Permission check for editing a workflow.

    Team-scoped workflows require administer permission on the team's project
    (the team must be linked to a project). Project-scoped workflows use the
    project directly. A workflow with neither is a global template and only
    an admin-equivalent caller (project_id resolved via team) may edit.
    """
    pid = project_id
    if pid is None and team_id is not None:
        from app.models.team import ProjectTeam

        result = await db.execute(
            select(ProjectTeam.project_id).where(ProjectTeam.team_id == team_id).limit(1)
        )
        pid = result.scalar()
    if pid is None:
        raise HTTPException(status_code=400, detail="工作流必须归属项目或团队")
    await ensure_project_permission(
        db, user, pid, PermissionResource.processes, PermissionAction.administer
    )
    return pid


async def _validate_work_item_transition_statuses(
    db: AsyncSession,
    project_id: uuid.UUID,
    from_status: str,
    to_status: str,
) -> None:
    from app.workflows.statuses import ensure_status_is_active

    await ensure_status_is_active(db, project_id, from_status)
    await ensure_status_is_active(db, project_id, to_status)


@router.get("/statuses", response_model=list[WorkflowStatusResponse])
async def list_work_item_statuses(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db,
        current_user,
        project_id,
        PermissionResource.work_items,
        PermissionAction.view,
    )
    return await list_project_statuses(db, project_id)


@router.post(
    "/statuses",
    response_model=WorkflowStatusResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_work_item_status(
    data: WorkflowStatusCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _ensure_owner(db, current_user, data.project_id, None)
    key = validate_status_key(data.key)
    if is_system_status(key):
        raise HTTPException(status_code=409, detail="不能创建系统保留状态 key")
    if data.category not in STATUS_CATEGORY_NAMES:
        raise HTTPException(status_code=422, detail="状态分类必须是 todo、in_progress 或 done")
    exists = await db.scalar(
        select(WorkflowStatus.id).where(
            WorkflowStatus.project_id == data.project_id,
            WorkflowStatus.key == key,
        )
    )
    if exists is not None:
        raise HTTPException(status_code=409, detail="该项目已存在此状态 key")
    status_row = WorkflowStatus(
        project_id=data.project_id,
        key=key,
        name=data.name.strip(),
        category=data.category,
        position=data.position,
        is_system=False,
        is_active=True,
    )
    db.add(status_row)
    await db.flush()
    await db.refresh(status_row)
    return status_row


@router.put("/statuses/{status_id}", response_model=WorkflowStatusResponse)
async def update_work_item_status_definition(
    status_id: uuid.UUID,
    data: WorkflowStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    status_row = await db.get(WorkflowStatus, status_id)
    if status_row is None:
        raise HTTPException(status_code=404, detail="事项状态不存在")
    await _ensure_owner(db, current_user, status_row.project_id, None)
    update_data = data.model_dump(exclude_unset=True)
    if status_row.is_system and "is_active" in update_data:
        raise HTTPException(status_code=409, detail="系统状态不能启停")
    if update_data.get("is_active") is False and status_row.is_active:
        await disable_status(db, status_row)
        update_data.pop("is_active", None)
    for field, value in update_data.items():
        setattr(status_row, field, value)
    db.info.pop("rdtools_workflow_status_cache", None)
    await db.flush()
    await db.refresh(status_row)
    return status_row


@router.get("/", response_model=list[WorkflowTransitionResponse])
async def list_workflow_transitions(
    project_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    entity_type: WorkflowEntityType | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(WorkflowTransition)
    if project_id:
        query = query.where(WorkflowTransition.project_id == project_id)
    if team_id:
        query = query.where(WorkflowTransition.team_id == team_id)
    if entity_type:
        query = query.where(WorkflowTransition.entity_type == entity_type.value)
    result = await db.execute(
        query.order_by(
            WorkflowTransition.entity_type,
            WorkflowTransition.sort_order,
            WorkflowTransition.created_at,
        )
    )
    return result.scalars().all()


@router.post("/", response_model=WorkflowTransitionResponse, status_code=status.HTTP_201_CREATED)
async def create_workflow_transition(
    data: WorkflowTransitionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project_id = await _ensure_owner(db, current_user, data.project_id, data.team_id)
    if data.entity_type == WorkflowEntityType.work_item:
        await _validate_work_item_transition_statuses(
            db, project_id, data.from_status, data.to_status
        )
    transition = WorkflowTransition(**data.model_dump())
    db.add(transition)
    await db.flush()
    await db.refresh(transition)
    invalidate_workflow_transition_cache(db)
    return transition


@router.post("/from-template", response_model=list[WorkflowTransitionResponse])
async def create_workflow_template(
    data: WorkflowTemplateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _ensure_owner(db, current_user, data.project_id, data.team_id)
    created = []
    for index, template in enumerate(WORKFLOW_TEMPLATES[data.entity_type]):
        transition = WorkflowTransition(
            project_id=data.project_id,
            team_id=data.team_id,
            entity_type=data.entity_type.value,
            sort_order=(index + 1) * 10,
            **template,
        )
        db.add(transition)
        created.append(transition)
    await db.flush()
    for transition in created:
        await db.refresh(transition)
    invalidate_workflow_transition_cache(db)
    return created


@router.put("/{transition_id}", response_model=WorkflowTransitionResponse)
async def update_workflow_transition(
    transition_id: uuid.UUID,
    data: WorkflowTransitionUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(WorkflowTransition).where(WorkflowTransition.id == transition_id)
    )
    transition = result.scalar_one_or_none()
    if not transition:
        raise HTTPException(status_code=404, detail="工作流流转不存在")

    project_id = await _ensure_owner(db, current_user, transition.project_id, transition.team_id)
    update_data = data.model_dump(exclude_unset=True)
    if transition.entity_type == WorkflowEntityType.work_item and any(
        field in update_data for field in ("from_status", "to_status")
    ):
        await _validate_work_item_transition_statuses(
            db,
            project_id,
            update_data.get("from_status", transition.from_status),
            update_data.get("to_status", transition.to_status),
        )
    for field, value in update_data.items():
        setattr(transition, field, value)
    await db.flush()
    await db.refresh(transition)
    invalidate_workflow_transition_cache(db)
    return transition


@router.delete("/{transition_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow_transition(
    transition_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(WorkflowTransition).where(WorkflowTransition.id == transition_id)
    )
    transition = result.scalar_one_or_none()
    if not transition:
        raise HTTPException(status_code=404, detail="工作流流转不存在")
    await _ensure_owner(db, current_user, transition.project_id, transition.team_id)
    await db.delete(transition)
    await db.flush()
    invalidate_workflow_transition_cache(db)


# ---------------------------------------------------------------------------
# Workflow graph (visualization)
# ---------------------------------------------------------------------------

def _fold_transition(
    t: WorkflowTransition,
    nodes: dict[str, WorkflowNode],
    incoming: dict[str, set[str]],
    outgoing: dict[str, set[str]],
    terminal_flags: dict[str, bool],
    edges: list[WorkflowEdge],
) -> None:
    """Fold one transition into the node/edge graph."""
    for st in (t.from_status, t.to_status):
        if st not in nodes:
            nodes[st] = WorkflowNode(status=st)
            incoming.setdefault(st, set())
            outgoing.setdefault(st, set())
    outgoing[t.from_status].add(t.to_status)
    incoming[t.to_status].add(t.from_status)
    if t.is_terminal:
        terminal_flags[t.to_status] = True
    nodes[t.from_status].color = nodes[t.from_status].color or t.node_color
    if t.node_position_x is not None and nodes[t.from_status].position_x is None:
        nodes[t.from_status].position_x = t.node_position_x
        nodes[t.from_status].position_y = t.node_position_y
    edges.append(
        WorkflowEdge(
            from_status=t.from_status, to_status=t.to_status, name=t.name,
            role_required=t.role_required, guard_description=t.guard_description,
            is_active=t.is_active,
        )
    )


@router.get("/graph", response_model=WorkflowGraph, tags=["工作流可视化"])
async def get_workflow_graph(
    project_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    entity_type: WorkflowEntityType = WorkflowEntityType.work_item,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return the workflow as a directed graph (nodes + edges) for the designer.

    Nodes are derived from every status that appears as a ``from_status`` or
    ``to_status`` in the configured transitions. Entry nodes are statuses that
    never appear as a ``to_status``; terminal nodes are marked by
    ``is_terminal`` (or have no outgoing transitions).
    """
    query = select(WorkflowTransition).where(WorkflowTransition.entity_type == entity_type.value)
    if project_id:
        query = query.where(WorkflowTransition.project_id == project_id)
    if team_id:
        query = query.where(WorkflowTransition.team_id == team_id)
    result = await db.execute(query.order_by(WorkflowTransition.sort_order))
    transitions = list(result.scalars().all())

    # Build node set + adjacency.
    nodes: dict[str, WorkflowNode] = {}
    incoming: dict[str, set[str]] = {}
    outgoing: dict[str, set[str]] = {}
    edges: list[WorkflowEdge] = []
    terminal_flags: dict[str, bool] = {}

    for t in transitions:
        _fold_transition(t, nodes, incoming, outgoing, terminal_flags, edges)

    for st, node in nodes.items():
        node.incoming = sorted(incoming.get(st, set()))
        node.outgoing = sorted(outgoing.get(st, set()))
        node.is_entry = not incoming.get(st)
        node.is_terminal = terminal_flags.get(st, False) or not outgoing.get(st)

    return WorkflowGraph(
        project_id=project_id, team_id=team_id, entity_type=entity_type,
        nodes=list(nodes.values()), edges=edges,
    )
