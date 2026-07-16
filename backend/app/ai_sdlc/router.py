"""AI SDLC Orchestrator API."""

from fastapi import APIRouter, Depends, status, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_sdlc.schemas import AISDLCPlanResponse, AISDLCRequest
from app.ai_sdlc.service import apply_sdlc_plan, build_sdlc_plan, ensure_project_exists
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User

router = APIRouter(prefix="/ai-sdlc", tags=["AI SDLC 编排"])


@router.post("/preview", response_model=AISDLCPlanResponse)
async def preview_sdlc_plan(
    request: AISDLCRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, request.project_id, PermissionResource.projects, PermissionAction.edit
    )
    await ensure_project_exists(db, request.project_id)
    return build_sdlc_plan(request)


@router.post("/apply", response_model=AISDLCPlanResponse, status_code=status.HTTP_201_CREATED)
async def apply_sdlc_plan_endpoint(
    request: AISDLCRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, request.project_id, PermissionResource.projects, PermissionAction.edit
    )
    return await apply_sdlc_plan(db, current_user, request)
