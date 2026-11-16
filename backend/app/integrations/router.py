"""Integration management router."""

import hashlib
import json
import secrets
import uuid
from typing import Any
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.integrations.schemas import (
    IntegrationCreate,
    IntegrationCreateResponse,
    IntegrationEventResponse,
    IntegrationResponse,
    IntegrationTestRequest,
    IntegrationUpdate,
    WebhookReceiveResponse,
)
from app.integrations.service import IntegrationService
from app.models.integration import Integration
from app.models.user import User
from app.core.observability.logging import get_logger

router = APIRouter(prefix="/integrations", tags=["集成管理"])
logger = get_logger("app.integrations.router")


async def _read_bounded_webhook_body(request: Request, maximum_bytes: int) -> bytes:
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > maximum_bytes:
        raise HTTPException(status_code=413, detail="Webhook payload 超出大小限制")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > maximum_bytes:
            raise HTTPException(status_code=413, detail="Webhook payload 超出大小限制")
        body.extend(chunk)
    return bytes(body)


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
    integration.last_sync_at = datetime.now(UTC).replace(tzinfo=None)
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


async def _load_webhook_integration(
    db: AsyncSession, integration_id: uuid.UUID, token: str
) -> Integration:
    """Load the integration and verify it is enabled and the token matches."""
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
    return integration


def _verified_webhook_payload(
    integration: Integration, raw_body: bytes, request: Request
) -> dict[str, Any]:
    """Verify the webhook signature, JSON shape, and repository binding."""
    from app.delivery.webhooks import repository_matches, verify_webhook_signature

    try:
        signature_valid = verify_webhook_signature(integration, raw_body, request.headers)
    except ValueError:
        signature_valid = False
    if not signature_valid:
        raise HTTPException(status_code=403, detail="Webhook 签名验证失败")
    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Webhook payload 必须为 JSON") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Webhook payload 必须为 JSON object")
    try:
        repository_valid = repository_matches(integration, payload)
    except ValueError:
        repository_valid = False
    if not repository_valid:
        raise HTTPException(status_code=403, detail="Webhook repository 不匹配集成配置")
    return payload


async def _receive_webhook_delivery(
    db: AsyncSession,
    integration: Integration,
    delivery_id: str,
    event_type: str,
    payload: dict[str, Any],
) -> tuple[bool, Any]:
    """Persist the delivery receipt, mapping conflicts onto HTTP errors."""
    from app.delivery.webhooks import DeliveryConflictError, receive_delivery

    try:
        return await receive_delivery(
            db, integration, delivery_id, event_type, payload,
        )
    except DeliveryConflictError:
        conflict_fingerprint = hashlib.sha256(
            delivery_id.encode("utf-8"),
        ).hexdigest()[:12]
        logger.warning(
            "webhook delivery ID reused with different content integration=%s delivery=%s",
            integration.id,
            conflict_fingerprint,
        )
        raise HTTPException(status_code=409, detail="Webhook delivery ID 已对应其他内容") from None
    except ValueError:
        raise HTTPException(status_code=400, detail="Webhook delivery ID 无效") from None


@router.post(
    "/webhooks/{integration_id}/{token}",
    response_model=WebhookReceiveResponse,
)
async def receive_webhook(
    integration_id: uuid.UUID,
    token: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Validate and persist a webhook receipt without waiting for its handler."""
    integration = await _load_webhook_integration(db, integration_id, token)

    from app.delivery.webhooks import (
        MAX_WEBHOOK_PAYLOAD_BYTES,
        extract_delivery_id,
        extract_event_type,
    )

    raw_body = await _read_bounded_webhook_body(request, MAX_WEBHOOK_PAYLOAD_BYTES)
    payload = _verified_webhook_payload(integration, raw_body, request)
    delivery_id = extract_delivery_id(request, payload)
    event_type = extract_event_type(request, payload)
    if not delivery_id:
        raise HTTPException(status_code=400, detail="缺少稳定的 webhook delivery ID")
    duplicated, event = await _receive_webhook_delivery(
        db, integration, delivery_id, event_type, payload
    )
    return {
        "status": "accepted",
        "delivery_id": delivery_id,
        "delivery_status": event.status,
        "processed": event.status == "processed",
        "duplicated": duplicated,
        "replayed": duplicated,
    }
