"""Outbound webhooks router."""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.outbound_webhook import OutboundWebhook, WebhookDeliveryLog
from app.models.user import User
from app.outbound_webhooks.schemas import (
    OutboundWebhookCreate,
    OutboundWebhookResponse,
    OutboundWebhookUpdate,
    WebhookDeliveryLogResponse,
    WebhookTestRequest,
)
from app.outbound_webhooks.service import OutboundWebhookService
from app.outbound_webhooks.security import validate_webhook_url

router = APIRouter(prefix="/outbound-webhooks", tags=["出站 Webhook"])


@router.get("/", response_model=list[OutboundWebhookResponse])
async def list_outbound_webhooks(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id is None:
        raise HTTPException(status_code=400, detail="project_id 必填")
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.integrations, PermissionAction.view,
    )
    query = select(OutboundWebhook)
    if project_id:
        query = query.where(OutboundWebhook.project_id == project_id)
    query = query.order_by(OutboundWebhook.created_at.desc())
    result = await db.execute(query)
    return result.scalars().all()


@router.post(
    "/",
    response_model=OutboundWebhookResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_outbound_webhook(
    data: OutboundWebhookCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, data.project_id,
        PermissionResource.integrations, PermissionAction.create,
    )
    try:
        await validate_webhook_url(data.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    events_str = json.dumps(data.events) if data.events else None
    headers_str = json.dumps(data.headers) if data.headers else None
    webhook = OutboundWebhook(
        project_id=data.project_id,
        name=data.name,
        url=data.url,
        secret=data.secret,
        events=events_str,
        headers=headers_str,
        enabled=data.enabled,
    )
    db.add(webhook)
    await db.flush()
    await db.refresh(webhook)
    return webhook


async def _prepare_webhook_update(update_data: dict) -> None:
    """Validate the URL and serialize list-valued fields in-place."""
    if update_data.get("url") is not None:
        try:
            await validate_webhook_url(update_data["url"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    for field in ("events", "headers"):
        value = update_data.get(field)
        if value is not None:
            update_data[field] = json.dumps(value)


@router.put("/{webhook_id}", response_model=OutboundWebhookResponse)
async def update_outbound_webhook(
    webhook_id: uuid.UUID,
    data: OutboundWebhookUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(OutboundWebhook).where(OutboundWebhook.id == webhook_id)
    )
    webhook = result.scalar_one_or_none()
    if not webhook:
        raise HTTPException(status_code=404, detail="Webhook 不存在")
    await ensure_project_permission(
        db, current_user, webhook.project_id,
        PermissionResource.integrations, PermissionAction.edit,
    )

    update_data = data.model_dump(exclude_unset=True)
    await _prepare_webhook_update(update_data)
    for field, value in update_data.items():
        setattr(webhook, field, value)

    await db.flush()
    await db.refresh(webhook)
    return webhook


@router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_outbound_webhook(
    webhook_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(OutboundWebhook).where(OutboundWebhook.id == webhook_id)
    )
    webhook = result.scalar_one_or_none()
    if not webhook:
        raise HTTPException(status_code=404, detail="Webhook 不存在")
    await ensure_project_permission(
        db, current_user, webhook.project_id,
        PermissionResource.integrations, PermissionAction.delete,
    )
    await db.delete(webhook)
    await db.flush()


@router.get("/{webhook_id}/logs", response_model=list[WebhookDeliveryLogResponse])
async def list_webhook_logs(
    webhook_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    webhook = await db.get(OutboundWebhook, webhook_id)
    if not webhook:
        raise HTTPException(status_code=404, detail="Webhook 不存在")
    await ensure_project_permission(
        db, current_user, webhook.project_id,
        PermissionResource.integrations, PermissionAction.view,
    )
    result = await db.execute(
        select(WebhookDeliveryLog)
        .where(WebhookDeliveryLog.webhook_id == webhook_id)
        .order_by(WebhookDeliveryLog.created_at.desc(), WebhookDeliveryLog.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return result.scalars().all()


@router.post("/test")
async def test_webhook_delivery(
    data: WebhookTestRequest,
    current_user: User = Depends(get_current_user),
):
    """Test webhook delivery without saving."""
    try:
        await validate_webhook_url(data.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    payload_bytes = json.dumps(data.payload, ensure_ascii=False).encode("utf-8")

    headers = {"Content-Type": "application/json"}
    if data.headers:
        headers.update(data.headers)
    if data.secret:
        sig = OutboundWebhookService.compute_hmac_signature(
            data.secret, payload_bytes
        )
        headers["X-Webhook-Signature"] = sig

    import httpx

    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            resp = await client.post(
                data.url, content=payload_bytes, headers=headers
            )
            return {
                "success": 200 <= resp.status_code < 300,
                "status_code": resp.status_code,
                "response_body": resp.text[:2000],
            }
    except Exception as exc:
        return {"success": False, "status_code": None, "response_body": str(exc)}
