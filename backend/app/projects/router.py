"""Projects router: HTTP mapping only (use cases live in service).

Per ADR 0004, all authorization, status-transition validation, persistence,
and cross-domain aggregation live in :mod:`app.projects.service`.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.code_agent.schemas import CodingAgentRunResponse
from app.models.permission import PermissionAction, PermissionResource
from app.models.project import ProjectStatus
from app.models.user import User
from app.projects import service as svc
from app.projects.milestone_schemas import (
    MilestoneCreate,
    MilestoneResponse,
    MilestoneUpdate,
)
from app.projects.overview_schemas import (
    ProjectOverview,
    TeamLinkCreate,
    TeamLinkResponse,
)
from app.projects.schemas import ProjectCreate, ProjectResponse, ProjectUpdate
from app.projects.workload import project_workload
from app.projects.workload_schemas import ProjectWorkloadResponse
from app.projects.timeline import project_timeline
from app.projects.timeline_schemas import ProjectTimelineResponse
from app.projects.ai_settings_schemas import (
    ProjectAIBudget,
    ProjectAIFeature,
    ProjectAISettingsResponse,
    ProjectAISettingsUpdate,
    ProjectAIUsageFeature,
)

router = APIRouter(prefix="/projects", tags=["项目管理"])


@router.get("/", response_model=list[ProjectResponse])
async def list_projects(
    portfolio_id: uuid.UUID | None = None,
    status_: ProjectStatus | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await svc.list_projects(
        db, current_user,
        portfolio_id=portfolio_id, status=status_, skip=skip, limit=limit,
    )


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await svc.authorize_project(db, current_user, project_id, PermissionAction.view)


@router.get("/{project_id}/ai-settings", response_model=ProjectAISettingsResponse)
async def get_project_ai_settings(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Read AI controls, monthly usage and per-feature adoption metrics."""
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.settings, PermissionAction.view
    )
    project = await svc.authorize_project(db, current_user, project_id, PermissionAction.view)
    from app.ai.budget import project_ai_budget_snapshot, project_ai_usage
    from app.ai.decisions import project_decision_metrics
    from app.ai.features import AI_FEATURES, is_feature_enabled

    now = datetime.now(UTC)
    month_start = date(now.year, now.month, 1)
    usage = await project_ai_usage(
        db, project_id, since=datetime.combine(month_start, datetime.min.time(), tzinfo=UTC)
    )
    decisions = await project_decision_metrics(db, project_id)
    by_task = decisions.get("by_task_type", {})
    task_feature = {
        "intake": "requirement.create",
        "requirement_refinement": "requirement.refine",
        "work_item_decomposition": "requirement.decompose",
    }
    rates: dict[str, list[float]] = {}
    for task_type, metrics in by_task.items():
        feature_id = task_feature.get(task_type)
        if feature_id and metrics.get("adoption_rate") is not None:
            rates.setdefault(feature_id, []).append(metrics["adoption_rate"])
    return ProjectAISettingsResponse(
        features=[
            ProjectAIFeature(
                id=feature.id,
                name=feature.name,
                description=feature.description,
                enabled=is_feature_enabled(project, feature.id),
            )
            for feature in AI_FEATURES
        ],
        budget=ProjectAIBudget.model_validate(
            await project_ai_budget_snapshot(db, project)
        ),
        usage=[
            ProjectAIUsageFeature(
                **row,
                adoption_rate=(
                    sum(rates[row["feature_id"]]) / len(rates[row["feature_id"]])
                    if row["feature_id"] in rates else None
                ),
            )
            for row in usage["features"]
        ],
    )


@router.put("/{project_id}/ai-settings", response_model=ProjectAISettingsResponse)
async def update_project_ai_settings(
    project_id: uuid.UUID,
    data: ProjectAISettingsUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Replace per-project AI switches and one monthly budget ceiling."""
    from app.ai.features import FEATURE_BY_ID

    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.settings, PermissionAction.administer
    )
    unknown = sorted(set(data.enabled_features) - FEATURE_BY_ID.keys())
    if unknown:
        raise HTTPException(status_code=422, detail={"code": "ai_feature_not_registered", "features": unknown})
    project = await svc.authorize_project(db, current_user, project_id, PermissionAction.edit)
    project.ai_settings = {
        "enabled_features": data.enabled_features,
        "monthly_token_budget": data.monthly_token_budget,
        "monthly_budget_usd": str(data.monthly_budget_usd) if data.monthly_budget_usd is not None else None,
    }
    await db.flush()
    return await get_project_ai_settings(project_id, db, current_user)


@router.get("/{project_id}/ai-features")
async def get_project_ai_features(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return only feature visibility needed by project creation interfaces."""
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.work_items, PermissionAction.create
    )
    project = await svc.authorize_project(db, current_user, project_id, PermissionAction.view)
    from app.ai.features import AI_FEATURES, is_feature_enabled

    return {
        "features": [
            {"id": feature.id, "enabled": is_feature_enabled(project, feature.id)}
            for feature in AI_FEATURES
        ]
    }


@router.get("/{project_id}/workload", response_model=ProjectWorkloadResponse)
async def get_project_workload(
    project_id: uuid.UUID,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    as_of: date | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Aggregate visible human work by date range without zero-filling unknowns."""
    today = date.today()
    range_start = date_from or today
    range_end = date_to or (range_start + timedelta(days=13))
    range_as_of = as_of or today
    if range_start > range_end:
        raise HTTPException(status_code=422, detail="开始日期不能晚于结束日期")
    if (range_end - range_start).days > 366:
        raise HTTPException(status_code=422, detail="负荷查询区间不能超过 367 天")
    await ensure_project_permission(
        db,
        current_user,
        project_id,
        PermissionResource.work_items,
        PermissionAction.view,
    )
    await ensure_project_permission(
        db,
        current_user,
        project_id,
        PermissionResource.sprints,
        PermissionAction.view,
    )
    return await project_workload(
        db,
        project_id=project_id,
        user=current_user,
        date_from=range_start,
        date_to=range_end,
        as_of=range_as_of,
    )


@router.get("/{project_id}/timeline", response_model=ProjectTimelineResponse)
async def get_project_timeline(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return the canonical project plan with only visible work items."""
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.work_items, PermissionAction.view
    )
    return await project_timeline(db, project_id, current_user)


@router.post("/", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    data: ProjectCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await svc.create_project(db, current_user, data.model_dump())


@router.put("/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: uuid.UUID,
    data: ProjectUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await svc.authorize_project(db, current_user, project_id, PermissionAction.edit)
    return await svc.update_project(db, project_id, data.model_dump(exclude_unset=True))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await svc.authorize_project(db, current_user, project_id, PermissionAction.delete)
    await svc.delete_project(db, project_id)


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
    await svc.authorize_project(db, current_user, project_id, PermissionAction.view)
    return await svc.list_milestones(db, project_id)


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
    await svc.authorize_project(db, current_user, project_id, PermissionAction.create)
    return await svc.create_milestone(db, project_id, data.model_dump())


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
    await svc.authorize_project(db, current_user, project_id, PermissionAction.edit)
    return await svc.update_milestone(
        db, project_id, milestone_id, data.model_dump(exclude_unset=True)
    )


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
    await svc.authorize_project(db, current_user, project_id, PermissionAction.delete)
    await svc.delete_milestone(db, project_id, milestone_id)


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
    await svc.authorize_project(db, current_user, project_id, PermissionAction.view)
    return await svc.list_project_teams(db, project_id)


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
    await svc.authorize_project(db, current_user, project_id, PermissionAction.administer)
    return await svc.attach_team(db, project_id, data.team_id, data.role)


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
    await svc.authorize_project(db, current_user, project_id, PermissionAction.administer)
    await svc.detach_team(db, project_id, team_id)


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
    project = await svc.authorize_project(db, current_user, project_id, PermissionAction.view)
    return await svc.project_overview(db, project)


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
    await svc.authorize_project(db, current_user, project_id, PermissionAction.view)
    return await svc.list_project_repositories(db, project_id)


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
    await svc.authorize_project(db, current_user, project_id, PermissionAction.view)
    return await svc.list_project_code_agent_runs(db, project_id, limit)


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
    await svc.authorize_project(db, current_user, project_id, PermissionAction.view)
    return await svc.list_project_approvals(db, project_id)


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
              "timeout_seconds": 1800(可选), "work_item_id": "<uuid>"(可选)}``
    """
    await svc.authorize_project(db, current_user, project_id, PermissionAction.create)
    return await svc.start_project_code_agent_run(db, current_user, project_id, body)
