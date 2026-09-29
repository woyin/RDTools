"""Delivery insight metrics across portfolios, teams, and projects."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.insights.schemas import DeliveryInsightsResponse
from app.models.release import Release, ReleaseItem
from app.models.test_run import TestRunResult, TestRunResultStatus
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.categories import statuses_in_category

router = APIRouter(prefix="/insights", tags=["研发洞察"])


async def _count(db: AsyncSession, query) -> int:
    result = await db.execute(query)
    return int(result.scalar_one() or 0)


def _scoped_work_item_query(
    portfolio_id: uuid.UUID | None,
    team_id: uuid.UUID | None,
    project_id: uuid.UUID | None,
):
    query = select(func.count(WorkItem.id))
    if portfolio_id:
        query = query.where(WorkItem.portfolio_id == portfolio_id)
    if team_id:
        query = query.where(WorkItem.team_id == team_id)
    if project_id:
        query = query.where(WorkItem.project_id == project_id)
    return query


@router.get("/delivery", response_model=DeliveryInsightsResponse)
async def delivery_insights(
    portfolio_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id:
        await ensure_project_permission(
            db, current_user, project_id, PermissionResource.projects, PermissionAction.view
        )
    base = _scoped_work_item_query(portfolio_id, team_id, project_id)
    backlog_count = await _count(
        db,
        base.where(WorkItem.status.in_(sorted(statuses_in_category("todo")))),
    )
    in_progress_count = await _count(db, base.where(WorkItem.status == "in_progress"))
    done_count = await _count(db, base.where(WorkItem.status.in_(sorted(statuses_in_category("done")))))
    validation_pending_count = await _count(db, base.where(WorkItem.status == "needs_validation"))

    validation_query = select(func.count(TestRunResult.id)).where(
        TestRunResult.status == TestRunResultStatus.failed.value
    )
    if project_id:
        validation_query = validation_query.join(WorkItem, WorkItem.id == TestRunResult.work_item_id).where(
            WorkItem.project_id == project_id
        )
    validation_failure_count = await _count(db, validation_query)

    release_risk_query = select(func.count(ReleaseItem.id)).join(Release).where(
        ReleaseItem.risk.is_not(None)
    )
    if project_id:
        release_risk_query = release_risk_query.where(Release.project_id == project_id)
    release_risk_count = await _count(db, release_risk_query)

    return DeliveryInsightsResponse(
        backlog_count=backlog_count,
        in_progress_count=in_progress_count,
        done_count=done_count,
        validation_pending_count=validation_pending_count,
        validation_failure_count=validation_failure_count,
        release_risk_count=release_risk_count,
    )
