"""Tests for T06: evidence-backed flow stage waiting times."""

import uuid
from datetime import datetime, timedelta, timezone
import httpx
import pytest

from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.audit_log import AuditLog
from app.models.work_item import WorkItem


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_flow_stages_calculates_distinct_stages(db_session, app_client, seed_project, seed_user):
    """T06: Flow stages separates coding, approval waiting, and verification."""
    wi_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    # 1. Create WorkItem
    item = WorkItem(
        id=wi_id,
        project_id=seed_project.id,
        title="阶段测量事项",
        status="in_progress",
        created_at=now - timedelta(hours=10),
    )
    db_session.add(item)

    # 2. Add transition audit: in_progress -> needs_validation at now - 4h (6h coding)
    db_session.add(AuditLog(
        user_id=seed_user.id,
        action="work_item.status_transition",
        entity_type="work_item",
        entity_id=str(wi_id),
        changes='{"status": {"from": "in_progress", "to": "needs_validation"}}',
        created_at=now - timedelta(hours=4),
    ))

    # 3. Add approval request: created at now - 3h, approved at now - 1h (2h waiting review)
    approval = ApprovalRequest(
        project_id=seed_project.id,
        entity_type="work_item",
        entity_id=wi_id,
        title="合并 PR 审批",
        requester_id=seed_user.id,
        approver_id=seed_user.id,
        status=ApprovalStatus.approved.value,
        created_at=now - timedelta(hours=3),
        decided_at=now - timedelta(hours=1),
    )
    db_session.add(approval)
    await db_session.flush()

    async with await _client(app_client) as c:
        res = await c.get(f"/api/v1/metrics/work-items/{wi_id}/flow-stages")
        assert res.status_code == 200
        data = res.json()
        assert data["work_item_id"] == str(wi_id)
        assert data["coding_active_hours"] >= 5.9
        assert data["waiting_review_hours"] >= 1.9
        assert data["approval_count"] == 1
