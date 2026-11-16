"""Projects use-case module: CRUD + milestones + team links + overview.

Encapsulates authorization, status-transition rules, persistence, and
cross-domain aggregation so the router only maps HTTP. Per ADR 0004.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import Integer, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.code_agent.service import CodeAgentError, CodeAgentService
from app.core.permissions import ensure_project_permission
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.coding_agent_run import CodingAgentRun
from app.models.milestone import Milestone, MilestoneStatus
from app.models.permission import PermissionAction, PermissionResource
from app.models.project import Project, ProjectStatus
from app.models.repository import Repository
from app.models.sprint import Sprint, SprintItem
from app.models.team import ProjectMember, ProjectTeam, Team, TeamRole
from app.models.user import User, UserKind, UserRole
from app.models.work_item import WorkItem
from app.projects.overview_schemas import ProjectOverview, SprintProgressItem, TeamLinkResponse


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


# ---------------------------------------------------------------------------
# Authorization + loading
# ---------------------------------------------------------------------------

async def authorize_project(
    db: AsyncSession,
    user: User,
    project_id: uuid.UUID,
    action: PermissionAction,
) -> Project:
    project = await load_project(db, project_id)
    await ensure_project_permission(
        db, user, project_id, PermissionResource.projects, action, project=project
    )
    return project


async def load_project(db: AsyncSession, project_id: uuid.UUID) -> Project:
    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


async def load_milestone(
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


# ---------------------------------------------------------------------------
# Key resolution
# ---------------------------------------------------------------------------

def derive_key_base(name: str) -> str:
    """Derive the base key from a project name ("Supply Chain" -> "SCM")."""
    tokens = [t for t in re.split(r"[\s\-_/]+", name.strip()) if t]
    base = "".join(t[0] for t in tokens).upper()[:4] if tokens else "PRJ"
    return base or "PRJ"


async def resolve_project_key(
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

    base = derive_key_base(name)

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


# ---------------------------------------------------------------------------
# Project CRUD
# ---------------------------------------------------------------------------

async def list_projects(
    db: AsyncSession,
    user: User,
    *,
    portfolio_id: uuid.UUID | None = None,
    status: ProjectStatus | None = None,
    skip: int = 0,
    limit: int = 50,
) -> list[Project]:
    query = select(Project)
    if user.role != UserRole.admin.value:
        member_projects = select(ProjectMember.project_id).where(
            ProjectMember.user_id == user.id
        )
        query = query.where(
            or_(Project.owner_id == user.id, Project.id.in_(member_projects))
        )
    if portfolio_id:
        query = query.where(Project.portfolio_id == portfolio_id)
    if status:
        query = query.where(Project.status == status)
    result = await db.execute(query.offset(skip).limit(limit))
    return list(result.scalars().all())


async def create_project(db: AsyncSession, user: User, data: dict) -> Project:
    key = await resolve_project_key(db, data["name"], data.get("key"))
    project = Project(
        name=data["name"],
        key=key,
        description=data.get("description"),
        status=data.get("status"),
        portfolio_id=data.get("portfolio_id"),
        owner_id=user.id,
    )
    db.add(project)
    await db.flush()

    from app.workflows.statuses import ensure_project_statuses

    await ensure_project_statuses(db, project.id)

    # JR-W01: every project gets a default board (待处理/进行中/待验证/完成)
    # covering all statuses; local import avoids the projects<->kanban cycle.
    from app.lean_kanban.service import ensure_default_board

    await ensure_default_board(db, project.id)

    await db.refresh(project)
    return project


def validate_status_transition(project: Project, new_status) -> None:
    """Raise 400 when the requested status change is not allowed."""
    allowed = _STATUS_TRANSITIONS.get(project.status, set())
    if new_status not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"不允许的状态流转: {project.status} -> {new_status}",
        )


async def update_project(
    db: AsyncSession, project_id: uuid.UUID, update_data: dict
) -> Project:
    project = await load_project(db, project_id)

    # Validate status transition when status changes.
    if "status" in update_data and update_data["status"] != project.status:
        new_status = (
            update_data["status"].value
            if hasattr(update_data["status"], "value")
            else update_data["status"]
        )
        validate_status_transition(project, new_status)

    # JR-M01: work item keys embed the project key, so a key change would
    # silently orphan every existing ``PROJ-N`` reference — forbid it once
    # the project has items (an empty project may still rename freely).
    if "key" in update_data:
        new_key = getattr(update_data["key"], "value", update_data["key"])
        if new_key != project.key:
            item_count = await db.scalar(
                select(func.count(WorkItem.id)).where(WorkItem.project_id == project_id)
            )
            if item_count:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "项目已有事项，禁止修改 key：事项编号以项目 key 为前缀，"
                        "变更会破坏既有事项编号（如 PROJ-1）"
                    ),
                )
            clash = await db.scalar(select(Project.id).where(Project.key == new_key))
            if clash is not None:
                raise HTTPException(status_code=409, detail=f"项目 key 已存在: {new_key}")

    for field, value in update_data.items():
        setattr(project, field, getattr(value, "value", value))

    await db.flush()
    await db.refresh(project)
    return project


async def delete_project(db: AsyncSession, project_id: uuid.UUID) -> None:
    project = await load_project(db, project_id)
    await db.delete(project)
    await db.flush()


# ---------------------------------------------------------------------------
# Milestones
# ---------------------------------------------------------------------------

async def list_milestones(db: AsyncSession, project_id: uuid.UUID) -> list[Milestone]:
    result = await db.execute(
        select(Milestone).where(Milestone.project_id == project_id).order_by(Milestone.due_date)
    )
    return list(result.scalars().all())


async def create_milestone(db: AsyncSession, project_id: uuid.UUID, data: dict) -> Milestone:
    milestone = Milestone(project_id=project_id, **data)
    db.add(milestone)
    await db.flush()
    await db.refresh(milestone)
    return milestone


async def update_milestone(
    db: AsyncSession, project_id: uuid.UUID, milestone_id: uuid.UUID, update_data: dict
) -> Milestone:
    milestone = await load_milestone(db, project_id, milestone_id)
    # Marking completed sets completed_at automatically if not provided.
    new_status = update_data.get("status")
    if new_status and getattr(new_status, "value", new_status) == MilestoneStatus.completed.value:
        if "completed_at" not in update_data or update_data.get("completed_at") is None:
            update_data["completed_at"] = datetime.now(UTC).replace(tzinfo=None)
    for field, value in update_data.items():
        setattr(milestone, field, getattr(value, "value", value))
    await db.flush()
    await db.refresh(milestone)
    return milestone


async def delete_milestone(
    db: AsyncSession, project_id: uuid.UUID, milestone_id: uuid.UUID
) -> None:
    milestone = await load_milestone(db, project_id, milestone_id)
    await db.delete(milestone)
    await db.flush()


# ---------------------------------------------------------------------------
# Team links (project <-> team)
# ---------------------------------------------------------------------------

async def list_project_teams(db: AsyncSession, project_id: uuid.UUID) -> list[TeamLinkResponse]:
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


async def attach_team(
    db: AsyncSession, project_id: uuid.UUID, team_id: uuid.UUID, role
) -> TeamLinkResponse:
    team = await db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="团队不存在")
    exists = await db.execute(
        select(ProjectTeam).where(
            ProjectTeam.project_id == project_id, ProjectTeam.team_id == team_id
        )
    )
    if exists.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="团队已关联到该项目")
    link = ProjectTeam(
        project_id=project_id, team_id=team_id,
        role=getattr(role, "value", role),
    )
    db.add(link)
    await db.flush()
    await db.refresh(link)
    return TeamLinkResponse(
        id=link.id, project_id=link.project_id, team_id=link.team_id,
        role=TeamRole(link.role), team_name=team.name,
        created_at=link.created_at, updated_at=link.updated_at,
    )


async def detach_team(db: AsyncSession, project_id: uuid.UUID, team_id: uuid.UUID) -> None:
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

async def project_overview(db: AsyncSession, project: Project) -> ProjectOverview:
    project_id = project.id

    # Work item counts by status.
    wi_rows = await db.execute(
        select(WorkItem.status, func.count(WorkItem.id))
        .where(WorkItem.project_id == project_id)
        .group_by(WorkItem.status)
    )
    work_item_counts = {row[0]: row[1] for row in wi_rows.all()}

    # Requirement count (JR-M08: requirements live on work items now).
    req_count = await _count(
        db, WorkItem, WorkItem.project_id == project_id, WorkItem.requirement_kind.is_not(None)
    )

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
                    WorkItem.status.in_(("done", "closed")).cast(Integer)
                ),
            )
            .join(WorkItem, WorkItem.id == SprintItem.work_item_id)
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
    member_count = (
        await db.scalar(
            select(func.count(ProjectMember.id))
            .select_from(ProjectMember)
            .join(User, User.id == ProjectMember.user_id)
            .where(
                ProjectMember.project_id == project_id,
                User.user_kind == UserKind.human.value,
            )
        )
    ) or 0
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

async def list_project_repositories(
    db: AsyncSession, project_id: uuid.UUID
) -> list[dict]:
    result = await db.execute(select(Repository).where(Repository.project_id == project_id))
    return [
        {
            "id": str(r.id), "name": r.name, "url": r.url,
            "default_branch": r.default_branch,
        }
        for r in result.scalars().all()
    ]


async def list_project_code_agent_runs(
    db: AsyncSession, project_id: uuid.UUID, limit: int = 50
) -> list[dict]:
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


async def list_project_approvals(
    db: AsyncSession, project_id: uuid.UUID
) -> list[dict]:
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


async def _select_project_repository(
    db: AsyncSession, project_id: uuid.UUID, requested_repo_id: object
) -> Repository:
    """Return the coding target repository of a project.

    Ambiguity is never resolved by silently taking the first repository:
    multi-repo projects must name the target explicitly.
    """
    repo_result = await db.execute(
        select(Repository).where(Repository.project_id == project_id)
    )
    repos = repo_result.scalars().all()
    if not repos:
        raise HTTPException(status_code=400, detail="该项目未配置仓库，无法启动 coding agent")
    if len(repos) == 1:
        return repos[0]
    if not requested_repo_id:
        raise HTTPException(
            status_code=400,
            detail="项目配置了多个仓库，必须显式指定 repository_id",
        )
    try:
        wanted = uuid.UUID(str(requested_repo_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="repository_id 必须是 UUID") from exc
    repo = next((r for r in repos if r.id == wanted), None)
    if repo is None:
        raise HTTPException(status_code=400, detail="repository_id 不属于该项目")
    return repo


async def _resolve_work_item_ref(
    db: AsyncSession, project_id: uuid.UUID, raw_work_item_id: object
) -> uuid.UUID | None:
    """Parse and validate the optional work item a coding run is started for."""
    if raw_work_item_id is None:
        return None
    work_item_id = raw_work_item_id
    if not isinstance(work_item_id, uuid.UUID):
        try:
            work_item_id = uuid.UUID(str(work_item_id))
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail="work_item_id 必须是 UUID"
            ) from exc
    linked_item = await db.get(WorkItem, work_item_id)
    if linked_item is None or linked_item.project_id != project_id:
        raise HTTPException(status_code=400, detail="工作项不存在或不属于该项目")
    return work_item_id


async def start_project_code_agent_run(

    db: AsyncSession,
    user: User,
    project_id: uuid.UUID,
    body: dict,
) -> CodingAgentRun:
    """从项目上下文启动 coding agent：自动选取项目第一个仓库作为编码目标。

    请求体: ``{"prompt": "...", "agent_name": "claude-code"(可选),
              "timeout_seconds": 1800(可选)}``
    """
    repo = await _select_project_repository(db, project_id, body.get("repository_id"))
    prompt = body.get("prompt")
    if not prompt:
        raise HTTPException(status_code=400, detail="prompt 不能为空")
    work_item_id = await _resolve_work_item_ref(
        db, project_id, body.get("work_item_id")
    )
    service = CodeAgentService(db)
    try:
        run = await service.start_run(
            user=user,
            repository_id=repo.id,
            prompt=prompt,
            agent_name=body.get("agent_name"),
            project_id=project_id,
            timeout_seconds=body.get("timeout_seconds"),
            work_item_id=work_item_id,
        )
    except CodeAgentError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await db.commit()
    return run
