"""Integration management router."""

import json
import secrets
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ci_integration.service import CIIntegrationService
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.git_integration.service import GitIntegrationService
from app.im_integration.service import IMIntegrationService
from app.integrations.schemas import (
    IntegrationCreate,
    IntegrationCreateResponse,
    IntegrationEventResponse,
    IntegrationResponse,
    IntegrationTestRequest,
    IntegrationUpdate,
)
from app.integrations.service import IntegrationService
from app.models.integration import Integration, IntegrationType
from app.models.user import User

router = APIRouter(prefix="/integrations", tags=["集成管理"])


@router.get("/", response_model=list[IntegrationResponse])
async def list_integrations(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.integrations, PermissionAction.view,
    )
    query = select(Integration)
    if project_id:
        query = query.where(Integration.project_id == project_id)
    query = query.order_by(Integration.created_at.desc())
    result = await db.execute(query)
    return result.scalars().all()


@router.post(
    "/",
    response_model=IntegrationCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_integration(
    data: IntegrationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, data.project_id,
        PermissionResource.integrations, PermissionAction.create,
    )
    config_str = json.dumps(data.config) if data.config else None
    integration = Integration(
        project_id=data.project_id,
        integration_type=data.integration_type.value,
        name=data.name,
        config=config_str,
        webhook_token=secrets.token_hex(32),
    )
    db.add(integration)
    await db.flush()
    await db.refresh(integration)
    return integration


@router.get("/{integration_id}", response_model=IntegrationResponse)
async def get_integration(
    integration_id: uuid.UUID,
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
    await ensure_project_permission(
        db, current_user, integration.project_id,
        PermissionResource.integrations, PermissionAction.delete,
    )
    await ensure_project_permission(
        db, current_user, integration.project_id,
        PermissionResource.integrations, PermissionAction.edit,
    )
    await ensure_project_permission(
        db, current_user, integration.project_id,
        PermissionResource.integrations, PermissionAction.view,
    )
    return integration


@router.put("/{integration_id}", response_model=IntegrationResponse)
async def update_integration(
    integration_id: uuid.UUID,
    data: IntegrationUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Integration).where(Integration.id == integration_id)
    )
    integration = result.scalar_one_or_none()
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")

    update_data = data.model_dump(exclude_unset=True)
    if "config" in update_data and update_data["config"] is not None:
        update_data["config"] = json.dumps(update_data["config"])
    for field, value in update_data.items():
        setattr(integration, field, value)

    await db.flush()
    await db.refresh(integration)
    return integration


@router.delete("/{integration_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_integration(
    integration_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Integration).where(Integration.id == integration_id)
    )
    integration = result.scalar_one_or_none()
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")
    await db.delete(integration)
    await db.flush()


@router.post("/test-connection")
async def test_connection(
    data: IntegrationTestRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, data.project_id,
        PermissionResource.integrations, PermissionAction.administer,
    )
    return await IntegrationService.test_connection(
        data.integration_type, data.config
    )


@router.post("/{integration_id}/sync", response_model=IntegrationResponse)
async def sync_integration(
    integration_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Integration).where(Integration.id == integration_id)
    )
    integration = result.scalar_one_or_none()
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")
    integration.last_sync_at = datetime.now(UTC)
    await db.flush()
    await db.refresh(integration)
    return integration


@router.get("/{integration_id}/events", response_model=list[IntegrationEventResponse])
async def list_integration_events(
    integration_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.models.integration import IntegrationEvent
    integration = await db.get(Integration, integration_id)
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")
    await ensure_project_permission(
        db, current_user, integration.project_id,
        PermissionResource.integrations, PermissionAction.view,
    )

    result = await db.execute(
        select(IntegrationEvent)
        .where(IntegrationEvent.integration_id == integration_id)
        .order_by(IntegrationEvent.created_at.desc(), IntegrationEvent.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return result.scalars().all()


async def _handle_git_webhook(
    db: AsyncSession, integration: Integration, payload: dict
) -> dict:
    handler = GitIntegrationService()
    event_type = payload.get("object_kind", "")
    if "pull_request" in payload or event_type == "merge_request":
        result = await handler.handle_pr_event(db, str(integration.id), payload)
    else:
        result = await handler.handle_push(db, str(integration.id), payload)
    return {"status": "ok", "result": result}


async def _handle_ci_webhook(
    db: AsyncSession, integration: Integration, payload: dict
) -> dict:
    handler = CIIntegrationService()
    if integration.integration_type == IntegrationType.github_actions.value:
        build_event = handler.parse_github_actions(payload)
    else:
        build_event = handler.parse_jenkins(payload)
    result = await handler.handle_build_event(db, str(integration.id), build_event)
    return {"status": "ok", "result": result}


async def _handle_im_webhook(
    db: AsyncSession, integration: Integration, payload: dict
) -> dict:
    handler = IMIntegrationService()
    text = handler._extract_message_text(payload, integration.integration_type)
    command = handler.parse_im_command(text)
    if command:
        event = await IntegrationService.record_event(
            db, integration.id, "im_command",
            external_id=payload.get("event_id"),
            payload=payload,
        )
        return {"status": "ok", "command": command.command, "event_id": str(event.id)}
    await IntegrationService.record_event(
        db, integration.id, "im_message",
        external_id=payload.get("event_id"),
        payload=payload,
    )
    return {"status": "ok", "message": "消息已记录"}


@router.post("/webhooks/{integration_id}/{token}")
async def receive_webhook(
    integration_id: uuid.UUID,
    token: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Public webhook receiver endpoint. No auth required; validates token."""
    result = await db.execute(
        select(Integration).where(Integration.id == integration_id)
    )
    integration = result.scalar_one_or_none()
    if not integration:
        raise HTTPException(status_code=404, detail="集成不存在")
    if not integration.enabled:
        raise HTTPException(status_code=400, detail="集成已禁用")
    if integration.webhook_token != token:
        raise HTTPException(status_code=403, detail="Webhook token 验证失败")

    payload = await request.json()

    # P12: Verify and deduplicate external delivery events
    from app.delivery.webhooks import extract_delivery_id, extract_event_type, deduplicate_and_record_delivery

    delivery_id = extract_delivery_id(request, payload)
    event_type = extract_event_type(request, payload)

    if delivery_id:
        duplicated, _event_row = await deduplicate_and_record_delivery(
            db, integration, delivery_id, event_type, payload
        )
        if duplicated:
            return {
                "status": "ok",
                "duplicated": True,
                "replayed": True,
                "message": f"Webhook delivery {delivery_id} already processed",
            }

    handlers = {
        IntegrationType.github.value: _handle_git_webhook,
        IntegrationType.gitlab.value: _handle_git_webhook,
        IntegrationType.github_actions.value: _handle_ci_webhook,
        IntegrationType.jenkins.value: _handle_ci_webhook,
        IntegrationType.feishu.value: _handle_im_webhook,
        IntegrationType.dingtalk.value: _handle_im_webhook,
        IntegrationType.slack.value: _handle_im_webhook,
    }
    handler = handlers.get(integration.integration_type)
    if handler is None:
        await IntegrationService.record_event(
            db, integration_id, "custom",
            payload=payload,
        )
        return {"status": "ok", "message": "事件已记录"}
    return await handler(db, integration, payload)
