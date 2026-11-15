"""Dev metrics API endpoints (Phase 1)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.sprint import Sprint
from app.models.user import User

from app.metrics.cycle_time import CycleTimeCalculator
from app.metrics.lead_time import LeadTimeCalculator
from app.metrics.throughput import ThroughputCalculator
from app.metrics.wip import WIPCalculator

router = APIRouter(prefix="/metrics", tags=["开发指标"])


@router.get("/work-items/{work_item_id}/cycle-time")
async def get_cycle_time(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get cycle time for a single work item."""
    calc = CycleTimeCalculator(db)
    hours = await calc.calculate_for_work_item(work_item_id)
    return {
        "work_item_id": str(work_item_id),
        "cycle_time_hours": hours,
        "cycle_time_days": round(hours / 24, 1) if hours else None,
    }


@router.get("/projects/{project_id}/cycle-time")
async def get_cycle_time_stats(
    project_id: uuid.UUID,
    days: int = Query(30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get cycle time statistics for a project."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    calc = CycleTimeCalculator(db)
    return await calc.calculate_for_project(project_id, days=days)


@router.get("/projects/{project_id}/lead-time")
async def get_lead_time_stats(
    project_id: uuid.UUID,
    days: int = Query(30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get lead time statistics for a project."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    calc = LeadTimeCalculator(db)
    return await calc.calculate_for_project(project_id, days=days)


@router.get("/projects/{project_id}/throughput")
async def get_throughput_stats(
    project_id: uuid.UUID,
    days: int = Query(30, ge=1, le=365),
    period: str = Query("day", pattern="^(day|week)$"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get throughput statistics for a project."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    calc = ThroughputCalculator(db)
    return await calc.calculate_for_project(project_id, days=days, period=period)


@router.get("/projects/{project_id}/wip")
async def get_wip_status(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get WIP (Work-In-Progress) status for a project."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    calc = WIPCalculator(db)
    return await calc.get_wip_status(project_id)


@router.get("/projects/{project_id}/bottlenecks")
async def get_bottlenecks(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Detect bottlenecks in the development process."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    calc = WIPCalculator(db)
    return await calc.detect_bottlenecks(project_id)


# ---------------------------------------------------------------------------
# Phase 2: DORA metrics
# ---------------------------------------------------------------------------

from app.metrics.dora import DORACalculator  # noqa: E402


@router.get("/projects/{project_id}/dora")
async def get_dora_metrics(
    project_id: uuid.UUID,
    days: int = Query(90, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get DORA Four Key Metrics for a project."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    calc = DORACalculator(db)
    return await calc.calculate(project_id, days=days)


# ---------------------------------------------------------------------------
# Phase 2: Sprint velocity, team health, quality trends
# ---------------------------------------------------------------------------

from app.metrics.sprint_velocity import SprintVelocityCalculator  # noqa: E402
from app.metrics.team_health import TeamHealthCalculator  # noqa: E402
from app.metrics.quality_trends import QualityTrendsCalculator  # noqa: E402


@router.get("/sprints/{sprint_id}/velocity")
async def get_sprint_velocity(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get sprint velocity (planned vs completed story points)."""
    calc = SprintVelocityCalculator(db)
    return await calc.get_sprint_velocity(sprint_id)


@router.get("/projects/{project_id}/velocity-trend")
async def get_velocity_trend(
    project_id: uuid.UUID,
    sprints: int = Query(6, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get velocity trend over the last N sprints."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    calc = SprintVelocityCalculator(db)
    return await calc.get_velocity_trend(project_id, sprint_count=sprints)


@router.get("/sprints/{sprint_id}/burndown")
async def get_burndown(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get sprint burndown chart data."""
    calc = SprintVelocityCalculator(db)
    return await calc.get_burndown(sprint_id)


@router.get("/teams/{team_id}/health")
async def get_team_health(
    team_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get team health metrics (workload balance, collaboration)."""
    calc = TeamHealthCalculator(db)
    return await calc.calculate(team_id)


@router.get("/projects/{project_id}/quality-trends")
async def get_quality_trends(
    project_id: uuid.UUID,
    days: int = Query(90, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get quality trend analysis for a project."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    calc = QualityTrendsCalculator(db)
    return await calc.calculate(project_id, days=days)


# ---------------------------------------------------------------------------
# Phase 3: AI anomaly detection and prediction
# ---------------------------------------------------------------------------

from app.metrics.anomaly_detection import AnomalyDetector  # noqa: E402
from app.metrics.prediction import PredictionEngine  # noqa: E402
from app.ai.service import get_ai_service  # noqa: E402


@router.get("/projects/{project_id}/anomalies")
async def get_anomalies(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Detect anomalies in development metrics (AI-enhanced)."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    try:
        ai_service = get_ai_service()
    except Exception:
        ai_service = None
    detector = AnomalyDetector(db, ai_service)
    return await detector.detect(project_id)


@router.get("/sprints/{sprint_id}/prediction")
async def get_sprint_prediction(
    sprint_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """AI prediction for sprint completion probability."""
    sprint = await db.get(Sprint, sprint_id)
    if sprint is None:
        raise HTTPException(status_code=404, detail="迭代不存在")
    await ensure_project_permission(
        db, _user, sprint.project_id,
        PermissionResource.sprints, PermissionAction.view,
    )
    try:
        ai_service = get_ai_service()
    except Exception:
        ai_service = None
    engine = PredictionEngine(db, ai_service)
    return await engine.predict_sprint_completion(sprint_id)


@router.get("/projects/{project_id}/delivery-prediction")
async def get_delivery_prediction(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """AI prediction for overall project delivery timeline."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    try:
        ai_service = get_ai_service()
    except Exception:
        ai_service = None
    engine = PredictionEngine(db, ai_service)
    return await engine.predict_project_delivery(project_id)


# ---------------------------------------------------------------------------
# Phase 4: Alerts and cache-optimized metrics
# ---------------------------------------------------------------------------

from app.metrics.alerts import AlertEngine  # noqa: E402
from app.metrics.cache import MetricsCache  # noqa: E402


@router.post("/projects/{project_id}/check-alerts")
async def check_alerts(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Check metric thresholds and create notifications for triggered alerts."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    engine = AlertEngine(db)
    triggered = await engine.check_and_notify(project_id)
    await db.commit()
    return {
        "project_id": str(project_id),
        "alerts_triggered": len(triggered),
        "details": triggered,
    }


@router.get("/projects/{project_id}/dashboard")
async def get_project_dashboard(
    project_id: uuid.UUID,
    days: int = Query(30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Aggregated dashboard using cached metrics for performance."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    cache = MetricsCache()

    cycle = await cache.get_or_compute(
        f"cycle_time:{project_id}:{days}",
        CycleTimeCalculator(db).calculate_for_project,
        project_id,
        days=days,
    )
    lead = await cache.get_or_compute(
        f"lead_time:{project_id}:{days}",
        LeadTimeCalculator(db).calculate_for_project,
        project_id,
        days=days,
    )
    throughput = await cache.get_or_compute(
        f"throughput:{project_id}:{days}",
        ThroughputCalculator(db).calculate_for_project,
        project_id,
        days=days,
    )
    # Reuse a single calculator instance for both WIP queries.
    wip_calc = WIPCalculator(db)
    wip = await wip_calc.get_wip_status(project_id)
    bottlenecks = await wip_calc.detect_bottlenecks(project_id)

    return {
        "project_id": str(project_id),
        "period_days": days,
        "cycle_time": cycle,
        "lead_time": lead,
        "throughput": throughput,
        "wip": wip,
        "bottlenecks": bottlenecks,
    }

# ---------------------------------------------------------------------------
# Phase 4: Git code review metrics + CI/CD build metrics
# ---------------------------------------------------------------------------

from app.metrics.git_metrics import GitMetricsCalculator  # noqa: E402
from app.metrics.cicd_metrics import CICDMetricsCalculator  # noqa: E402
from app.metrics.flow_stages import FlowStagesCalculator  # noqa: E402


@router.get("/work-items/{work_item_id}/flow-stages")
async def get_work_item_flow_stages(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get evidence-backed flow stage durations and waiting times (T06)."""
    calc = FlowStagesCalculator(db)
    return await calc.calculate_work_item_stages(work_item_id)


@router.get("/projects/{project_id}/git-metrics")
async def get_git_metrics(
    project_id: uuid.UUID,
    days: int = Query(30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get Git code review and commit metrics for a project."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    calc = GitMetricsCalculator(db)
    return await calc.calculate(project_id, days=days)


@router.get("/projects/{project_id}/cicd-metrics")
async def get_cicd_metrics(
    project_id: uuid.UUID,
    days: int = Query(30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Get CI/CD build and deployment metrics for a project."""
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    calc = CICDMetricsCalculator(db)
    return await calc.calculate(project_id, days=days)


# ---------------------------------------------------------------------------
# M06 (R33): AI-era efficiency metrics
# ---------------------------------------------------------------------------

from app.metrics.ai_efficiency import AIEfficiencyCalculator  # noqa: E402


@router.get("/projects/{project_id}/ai-efficiency")
async def get_ai_efficiency_metrics(
    project_id: uuid.UUID,
    days: int = Query(90, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """AI-era efficiency: autonomy rate, first-pass rate, human bottleneck.

    Replaces story points for hybrid human-agent teams (M06).
    """
    await ensure_project_permission(
        db, _user, project_id, PermissionResource.projects, PermissionAction.view
    )
    calc = AIEfficiencyCalculator(db)
    return await calc.summary(project_id, days=days)
