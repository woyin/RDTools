"""Workspace aggregation router (A24)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.work_items.access import WorkItemPrincipal
from app.workspace.queries import workspace_summary
from app.workspace.schemas import WorkspaceSummary

router = APIRouter(prefix="/workspace", tags=["工作台"])


@router.get("/summary", response_model=WorkspaceSummary)
async def get_workspace_summary(
    limit_per_category: int = Query(10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """按权限聚合当前调用者待处理的六类工作队列。"""
    summary = await workspace_summary(
        db,
        WorkItemPrincipal.from_request(current_user),
        limit_per_category=limit_per_category,
    )
    return WorkspaceSummary(**summary)
