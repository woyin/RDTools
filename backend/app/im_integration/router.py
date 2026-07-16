"""IM integration router."""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.im_integration.schemas import IMNotification
from app.im_integration.service import IMIntegrationService
from app.models.integration import Integration
from app.models.user import User

router = APIRouter(prefix="/im-integration", tags=["IM 集成"])


@router.post("/{integration_id}/send")
async def send_im_notification(
    integration_id: uuid.UUID,
    notification: IMNotification,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Integration).where(Integration.id == integration_id)
    )
    integration = result.scalar_one_or_none()
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")
    await ensure_project_permission(
        db, current_user, integration.project_id,
        PermissionResource.integrations, PermissionAction.edit,
    )

    config = {}
    if integration.config:
        try:
            config = json.loads(integration.config)
        except (json.JSONDecodeError, TypeError):
            config = {}

    success = await IMIntegrationService.send_im_notification(
        integration.integration_type, config, notification
    )
    if success:
        return {"status": "ok", "message": "通知发送成功"}
    return {"status": "error", "message": "通知发送失败"}
