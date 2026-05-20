"""Outbound webhooks router."""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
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

router = APIRouter(prefix="/outbound-webhooks", tags=["出站 Webhook"])


@router.get("/", response_model=list[OutboundWebhookResponse])
async def list_outbound_webhooks(
    project_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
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

    update_data = data.model_dump(exclude_unset=True)
    if "events" in update_data and update_data["events"] is not None:
        update_data["events"] = json.dumps(update_data["events"])
    if "headers" in update_data and update_data["headers"] is not None:
        update_data["headers"] = json.dumps(update_data["headers"])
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
    await db.delete(webhook)
    await db.flush()


@router.get("/{webhook_id}/logs", response_model=list[WebhookDeliveryLogResponse])
async def list_webhook_logs(
    webhook_id: uuid.UUID,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(WebhookDeliveryLog)
        .where(WebhookDeliveryLog.webhook_id == webhook_id)
        .order_by(WebhookDeliveryLog.created_at.desc())
        .limit(limit)
    )
    return result.scalars().all()


@router.post("/test")
async def test_webhook_delivery(
    data: WebhookTestRequest,
    current_user: User = Depends(get_current_user),
):
    """Test webhook delivery without saving."""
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
        async with httpx.AsyncClient(timeout=15) as client:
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
