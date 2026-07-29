"""Projects router: full CRUD + milestones + team links + overview + sub-resources.

Fusion points:
* Milestones — project-scoped delivery checkpoints (new).
* Team links — attach teams to a project (reuses ProjectTeam model).
* Overview — cross-domain aggregate (work_items, requirements, sprints,
  milestones, members, repos, pending approvals, active sprint progress).
* Sub-resources — unified listing of sprints / repositories / coding-agent
  runs / approvals scoped to a project, so the project page is one stop.
* Status guard — validates project status transitions on update.
"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import Integer, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.code_agent.schemas import CodingAgentRunResponse
from app.code_agent.service import CodeAgentError, CodeAgentService
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.coding_agent_run import CodingAgentRun
from app.models.milestone import Milestone, MilestoneStatus
from app.models.project import Project, ProjectStatus
from app.models.permission import PermissionAction, PermissionResource
from app.models.repository import Repository
from app.models.requirement import Requirement
from app.models.sprint import Sprint, SprintItem, SprintItemStatus
from app.models.team import ProjectMember, ProjectTeam, Team
from app.models.user import User, UserRole
from app.models.work_item import WorkItem, WorkItemStatus
from app.projects.milestone_schemas import (
    MilestoneCreate,
    MilestoneResponse,
    MilestoneUpdate,
)
from app.projects.overview_schemas import (
    ProjectOverview,
    SprintProgressItem,
    TeamLinkCreate,
    TeamLinkResponse,
)
from app.projects.schemas import ProjectCreate, ProjectResponse, ProjectUpdate

router = APIRouter(prefix="/projects", tags=["项目管理"])


async def _resolve_project_key(
    db: AsyncSession, name: str, requested: str | None
) -> str:
    """Return a unique project key.

    If the caller supplied a key, validate uniqueness (409 on conflict).
    Otherwise derive a key from the project name: take the first letter of
    each token, uppercased (e.g. "Supply Chain Management" -> "SCM"), capped
    at 4 characters. On collision append an auto-incrementing numeric suffix.
    """
    if requested:
        existing = await db.execute(select(Project).where(Project.key == requested))
        if existing.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="项目Key已存在")
        return requested

    import re

    tokens = [t for t in re.split(r"[\s\-_/]+", name.strip()) if t]
    base = "".join(t[0] for t in tokens).upper()[:4] if tokens else "PRJ"
    if not base:
        base = "PRJ"

    rows = await db.execute(
        select(Project.key).where(Project.key.like(f"{base}%"))
    )
    used = {row[0] for row in rows.all()}
    if base not in used:
        return base
    n = 2
    while f"{base}{n}" in used:
        n += 1
    return f"{base}{n}"


# Allowed status transitions for a project.
_STATUS_TRANSITIONS: dict[str, set[str]] = {
    ProjectStatus.planning.value: {
        ProjectStatus.planning.value,
        ProjectStatus.active.value,
        ProjectStatus.archived.value,
    },
    ProjectStatus.active.value: {
        ProjectStatus.archived.value,
        ProjectStatus.completed.value,
        ProjectStatus.active.value,
        ProjectStatus.planning.value,
    },
    ProjectStatus.archived.value: {
        ProjectStatus.active.value,
        ProjectStatus.archived.value,
        ProjectStatus.planning.value,
    },
    ProjectStatus.completed.value: {
        ProjectStatus.active.value,
        ProjectStatus.completed.value,
        ProjectStatus.planning.value,
    },
}


@router.get("/", response_model=list[ProjectResponse])
async def list_projects(
    portfolio_id: uuid.UUID | None = None,
    status_: ProjectStatus | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(Project)
    if current_user.role != UserRole.admin.value:
        member_projects = select(ProjectMember.project_id).where(
            ProjectMember.user_id == current_user.id
        )
        query = query.where(
            or_(Project.owner_id == current_user.id, Project.id.in_(member_projects))
        )
    if portfolio_id:
        query = query.where(Project.portfolio_id == portfolio_id)
    if status_:
        query = query.where(Project.status == status_)
    result = await db.execute(query.offset(skip).limit(limit))
    return result.scalars().all()


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.view)
    project = await _load_project(db, project_id)
    return project


@router.post("/", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    data: ProjectCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    key = await _resolve_project_key(db, data.name, data.key)
    project = Project(
        name=data.name,
        key=key,
        description=data.description,
        status=data.status,
        portfolio_id=data.portfolio_id,
        owner_id=current_user.id,
    )
    db.add(project)
    await db.flush()
    await db.refresh(project)
    return project


@router.put("/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: uuid.UUID,
    data: ProjectUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.edit)
    project = await _load_project(db, project_id)
    update_data = data.model_dump(exclude_unset=True)

    # Validate status transition when status changes.
    if "status" in update_data and update_data["status"] != project.status:
        new_status = (
            update_data["status"].value
            if hasattr(update_data["status"], "value")
            else update_data["status"]
        )
        allowed = _STATUS_TRANSITIONS.get(project.status, set())
        if new_status not in allowed:
            raise HTTPException(
                status_code=400,
                detail=f"不允许的状态流转: {project.status} -> {new_status}",
            )

    for field, value in update_data.items():
        setattr(project, field, getattr(value, "value", value))

    await db.flush()
    await db.refresh(project)
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.delete)
    project = await _load_project(db, project_id)
    await db.delete(project)
    await db.flush()


# ---------------------------------------------------------------------------
# Milestones
# ---------------------------------------------------------------------------

@router.get(
    "/{project_id}/milestones",
    response_model=list[MilestoneResponse],
    tags=["项目里程碑"],
)
async def list_milestones(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.view)
    await _load_project(db, project_id)
    result = await db.execute(
        select(Milestone).where(Milestone.project_id == project_id).order_by(Milestone.due_date)
    )
    return result.scalars().all()


@router.post(
    "/{project_id}/milestones",
    response_model=MilestoneResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["项目里程碑"],
)
async def create_milestone(
    project_id: uuid.UUID,
    data: MilestoneCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.create)
    await _load_project(db, project_id)
    milestone = Milestone(project_id=project_id, **data.model_dump())
    db.add(milestone)
    await db.flush()
    await db.refresh(milestone)
    return milestone


@router.put(
    "/{project_id}/milestones/{milestone_id}",
    response_model=MilestoneResponse,
    tags=["项目里程碑"],
)
async def update_milestone(
    project_id: uuid.UUID,
    milestone_id: uuid.UUID,
    data: MilestoneUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.edit)
    milestone = await _load_milestone(db, project_id, milestone_id)
    update_data = data.model_dump(exclude_unset=True)
    # Marking completed sets completed_at automatically if not provided.
    new_status = update_data.get("status")
    if new_status and getattr(new_status, "value", new_status) == MilestoneStatus.completed.value:
        if "completed_at" not in update_data or update_data.get("completed_at") is None:
            update_data["completed_at"] = datetime.now(UTC)
    for field, value in update_data.items():
        setattr(milestone, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(milestone)
    return milestone


@router.delete(
    "/{project_id}/milestones/{milestone_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["项目里程碑"],
)
async def delete_milestone(
    project_id: uuid.UUID,
    milestone_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.delete)
    milestone = await _load_milestone(db, project_id, milestone_id)
    await db.delete(milestone)
    await db.flush()


# ---------------------------------------------------------------------------
# Team links (project <-> team)
# ---------------------------------------------------------------------------

@router.get(
    "/{project_id}/teams",
    response_model=list[TeamLinkResponse],
    tags=["项目团队"],
)
async def list_project_teams(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.view)
    await _load_project(db, project_id)
    result = await db.execute(
        select(ProjectTeam, Team.name)
        .join(Team, Team.id == ProjectTeam.team_id)
        .where(ProjectTeam.project_id == project_id)
    )
    rows = result.all()
    return [
        TeamLinkResponse(
            id=pt.id, project_id=pt.project_id, team_id=pt.team_id,
            role=pt.role, team_name=name, created_at=pt.created_at, updated_at=pt.updated_at,
        )
        for pt, name in rows
    ]


@router.post(
    "/{project_id}/teams",
    response_model=TeamLinkResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["项目团队"],
)
async def attach_team(
    project_id: uuid.UUID,
    data: TeamLinkCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.administer)
    await _load_project(db, project_id)
    team = await db.get(Team, data.team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="团队不存在")
    exists = await db.execute(
        select(ProjectTeam).where(
            ProjectTeam.project_id == project_id, ProjectTeam.team_id == data.team_id
        )
    )
    if exists.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="团队已关联到该项目")
    link = ProjectTeam(
        project_id=project_id, team_id=data.team_id,
        role=getattr(data.role, "value", data.role),
    )
    db.add(link)
    await db.flush()
    await db.refresh(link)
    return TeamLinkResponse(
        id=link.id, project_id=link.project_id, team_id=link.team_id,
        role=link.role, team_name=team.name, created_at=link.created_at, updated_at=link.updated_at,
    )


@router.delete(
    "/{project_id}/teams/{team_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["项目团队"],
)
async def detach_team(
    project_id: uuid.UUID,
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.administer)
    await _load_project(db, project_id)
    result = await db.execute(
        select(ProjectTeam).where(
            ProjectTeam.project_id == project_id, ProjectTeam.team_id == team_id
        )
    )
    link = result.scalar_one_or_none()
    if link is None:
        raise HTTPException(status_code=404, detail="团队未关联到该项目")
    await db.delete(link)
    await db.flush()


# ---------------------------------------------------------------------------
# Overview (cross-domain aggregation)
# ---------------------------------------------------------------------------

@router.get(
    "/{project_id}/overview",
    response_model=ProjectOverview,
    tags=["项目概览"],
)
async def get_project_overview(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.view)
    project = await _load_project(db, project_id)

    # Work item counts by status.
    wi_rows = await db.execute(
        select(WorkItem.status, func.count(WorkItem.id))
        .where(WorkItem.project_id == project_id)
        .group_by(WorkItem.status)
    )
    work_item_counts = {row[0]: row[1] for row in wi_rows.all()}

    # Requirement count.
    req_count = await _count(db, Requirement, Requirement.project_id == project_id)

    # Sprint count + active sprint progress. Load all sprints once, then a
    # single grouped query for per-sprint item totals (avoids N+1 queries
    # when a project has many active sprints).
    sprint_rows = await db.execute(
        select(Sprint).where(Sprint.project_id == project_id)
    )
    sprints = list(sprint_rows.scalars().all())
    active = [sp for sp in sprints if sp.status == "active"]
    totals: dict[uuid.UUID, tuple[int, int]] = {}
    if active:
        active_ids = [sp.id for sp in active]
        prog_rows = await db.execute(
            select(
                SprintItem.sprint_id,
                func.count(SprintItem.id),
                func.sum(
                    (SprintItem.status == SprintItemStatus.done.value).cast(Integer)
                ),
            )
            .where(SprintItem.sprint_id.in_(active_ids))
            .group_by(SprintItem.sprint_id)
        )
        for sid, total, done in prog_rows.all():
            totals[sid] = (total or 0, done or 0)
    active_sprints = [
        SprintProgressItem(
            id=sp.id, name=sp.name, status=sp.status,
            total_items=totals.get(sp.id, (0, 0))[0],
            done_items=totals.get(sp.id, (0, 0))[1],
        )
        for sp in active
    ]

    # Open milestone count.
    open_ms = await _count(
        db, Milestone,
        Milestone.project_id == project_id,
        Milestone.status != MilestoneStatus.completed.value,
    )
    # Member count.
    member_count = await _count(db, ProjectMember, ProjectMember.project_id == project_id)
    # Repository count.
    repo_count = await _count(db, Repository, Repository.project_id == project_id)
    # Pending approvals for the project.
    pending_appr = await _count(
        db, ApprovalRequest,
        ApprovalRequest.project_id == project_id,
        ApprovalRequest.status == ApprovalStatus.pending.value,
    )

    return ProjectOverview(
        project_id=project.id,
        work_item_counts=work_item_counts,
        requirement_count=req_count,
        sprint_count=len(sprints),
        open_milestone_count=open_ms,
        member_count=member_count,
        repository_count=repo_count,
        pending_approval_count=pending_appr,
        active_sprints=active_sprints,
    )


# ---------------------------------------------------------------------------
# Sub-resource listings scoped to a project (fusion convenience)
# ---------------------------------------------------------------------------

@router.get(
    "/{project_id}/repositories",
    response_model=list[dict],
    tags=["项目资源"],
)
async def list_project_repositories(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.view)
    await _load_project(db, project_id)
    result = await db.execute(select(Repository).where(Repository.project_id == project_id))
    return [
        {
            "id": str(r.id), "name": r.name, "url": r.url,
            "default_branch": r.default_branch,
        }
        for r in result.scalars().all()
    ]


@router.get(
    "/{project_id}/coding-agent-runs",
    response_model=list[dict],
    tags=["项目资源"],
)
async def list_project_code_agent_runs(
    project_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.view)
    await _load_project(db, project_id)
    result = await db.execute(
        select(CodingAgentRun)
        .where(CodingAgentRun.project_id == project_id)
        .order_by(CodingAgentRun.created_at.desc())
        .limit(limit)
    )
    return [
        {
            "id": str(r.id), "agent_name": r.agent_name, "status": r.status,
            "summary": r.summary, "created_at": r.created_at.isoformat() if r.created_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        }
        for r in result.scalars().all()
    ]


@router.get(
    "/{project_id}/approvals",
    response_model=list[dict],
    tags=["项目资源"],
)
async def list_project_approvals(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _authorize_project(db, current_user, project_id, PermissionAction.view)
    await _load_project(db, project_id)
    result = await db.execute(
        select(ApprovalRequest)
        .where(ApprovalRequest.project_id == project_id)
        .order_by(ApprovalRequest.created_at.desc())
    )
    return [
        {
            "id": str(a.id), "title": a.title, "status": a.status,
            "entity_type": a.entity_type, "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in result.scalars().all()
    ]


@router.post(
    "/{project_id}/coding-agent-runs",
    response_model=CodingAgentRunResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["项目资源"],
    summary="在项目主仓库上启动 coding agent（融合便捷接口）",
)
async def start_project_code_agent_run(
    project_id: uuid.UUID,
    body: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """从项目上下文启动 coding agent：自动选取项目第一个仓库作为编码目标。

    请求体: ``{"prompt": "...", "agent_name": "claude-code"(可选),
              "timeout_seconds": 1800(可选)}``
    """
    await _authorize_project(db, current_user, project_id, PermissionAction.create)
    await _load_project(db, project_id)
    repo_result = await db.execute(
        select(Repository).where(Repository.project_id == project_id).limit(1)
    )
    repo = repo_result.scalars().first()
    if repo is None:
        raise HTTPException(status_code=400, detail="该项目未配置仓库，无法启动 coding agent")
    prompt = body.get("prompt")
    if not prompt:
        raise HTTPException(status_code=400, detail="prompt 不能为空")
    service = CodeAgentService(db)
    try:
        run = await service.start_run(
            user=current_user,
            repository_id=repo.id,
            prompt=prompt,
            agent_name=body.get("agent_name"),
            project_id=project_id,
            timeout_seconds=body.get("timeout_seconds"),
        )
    except CodeAgentError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await db.commit()
    return run


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _authorize_project(
    db: AsyncSession,
    user: User,
    project_id: uuid.UUID,
    action: PermissionAction,
) -> None:
    if not await db.scalar(select(Project.id).where(Project.id == project_id)):
        raise HTTPException(status_code=404, detail="项目不存在")
    await ensure_project_permission(
        db, user, project_id, PermissionResource.projects, action
    )

async def _load_project(db: AsyncSession, project_id: uuid.UUID) -> Project:
    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


async def _load_milestone(
    db: AsyncSession, project_id: uuid.UUID, milestone_id: uuid.UUID
) -> Milestone:
    result = await db.execute(
        select(Milestone).where(
            Milestone.id == milestone_id, Milestone.project_id == project_id
        )
    )
    milestone = result.scalar_one_or_none()
    if milestone is None:
        raise HTTPException(status_code=404, detail="里程碑不存在")
    return milestone


async def _count(db: AsyncSession, model, *filters) -> int:
    stmt = select(func.count(model.id))
    for f in filters:
        stmt = stmt.where(f)
    result = await db.execute(stmt)
    return result.scalar() or 0
