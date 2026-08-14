"""Extra audit-log tests: router query filters and service request capture."""

import uuid
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest

from app.audit_logs.service import AuditService
from app.models.audit_log import AuditLog
from app.models.user import UserRole


def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_list_audit_logs_with_all_filters(db_session, app_client, seed_user):
    seed_user.role = UserRole.admin.value
    entry = AuditLog(
        user_id=seed_user.id,
        action="project.created",
        entity_type="project",
        entity_id=str(uuid.uuid4()),
    )
    db_session.add(entry)
    await db_session.flush()

    async with _client(app_client) as c:
        r = await c.get(
            "/api/v1/audit-logs/",
            params={
                "action": "project.created",
                "entity_type": "project",
                "entity_id": entry.entity_id,
                "user_id": str(seed_user.id),
                "date_from": "2000-01-01T00:00:00",
                "date_to": "2100-01-01T00:00:00",
            },
        )
        assert r.status_code == 200, r.text
        rows = r.json()
        assert len(rows) == 1
        assert rows[0]["action"] == "project.created"


@pytest.mark.asyncio
async def test_log_action_captures_request_metadata(db_session):
    request = SimpleNamespace(
        client=SimpleNamespace(host="10.1.2.3"),
        headers={"user-agent": "pytest-agent"},
    )
    entry = await AuditService.log_action(
        db_session,
        user_id=None,
        action="thing.done",
        entity_type="thing",
        entity_id="t1",
        changes={"a": 1},
        request=request,
    )
    assert entry.ip_address == "10.1.2.3"
    assert entry.user_agent == "pytest-agent"
    assert entry.changes is not None


@pytest.mark.asyncio
async def test_log_action_request_without_client(db_session):
    request = SimpleNamespace(client=None, headers={})
    entry = await AuditService.log_action(
        db_session,
        action="thing.done2",
        entity_type="thing",
        request=request,
    )
    assert entry.ip_address is None
    assert entry.user_agent is None
