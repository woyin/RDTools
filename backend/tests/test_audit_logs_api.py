"""Audit log API tests: logging, listing, filtering, admin-only access."""

import uuid

import httpx
import pytest

from app.audit_logs.service import AuditService
from app.main import app
from app.models.user import User, UserRole


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _make_admin(db_session, user: User) -> User:
    """Promote user to admin role."""
    user.role = UserRole.admin.value
    await db_session.flush()
    await db_session.refresh(user)
    return user


@pytest.mark.asyncio
async def test_log_action_creates_entry(db_session, seed_user):
    entry = await AuditService.log_action(
        db_session,
        user_id=seed_user.id,
        action="create",
        entity_type="work_item",
        entity_id=str(uuid.uuid4()),
        changes={"title": {"old": None, "new": "My Item"}},
    )
    assert entry.id is not None
    assert entry.action == "create"
    assert entry.entity_type == "work_item"
    assert entry.user_id == seed_user.id


@pytest.mark.asyncio
async def test_log_action_stores_changes_as_json(db_session, seed_user):
    changes = {"status": {"old": "open", "new": "closed"}}
    entry = await AuditService.log_action(
        db_session,
        user_id=seed_user.id,
        action="update",
        entity_type="issue",
        changes=changes,
    )
    import json

    parsed = json.loads(entry.changes)
    assert parsed == changes


@pytest.mark.asyncio
async def test_list_audit_logs_admin(db_session, app_client, seed_user):
    seed_user = await _make_admin(db_session, seed_user)
    await AuditService.log_action(
        db_session,
        user_id=seed_user.id,
        action="create",
        entity_type="project",
        entity_id=str(uuid.uuid4()),
    )

    async with await _client(app_client) as c:
        r = await c.get("/api/v1/audit-logs/")
        assert r.status_code == 200
        assert len(r.json()) >= 1


@pytest.mark.asyncio
async def test_list_audit_logs_forbidden_for_non_admin(db_session, app_client, seed_user):
    # seed_user is developer by default (non-admin)
    async with await _client(app_client) as c:
        r = await c.get("/api/v1/audit-logs/")
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_list_audit_logs_with_filters(db_session, app_client, seed_user):
    seed_user = await _make_admin(db_session, seed_user)
    entity_id = str(uuid.uuid4())
    await AuditService.log_action(
        db_session,
        user_id=seed_user.id,
        action="delete",
        entity_type="requirement",
        entity_id=entity_id,
    )

    async with await _client(app_client) as c:
        r = await c.get(
            f"/api/v1/audit-logs/?action=delete&entity_type=requirement&entity_id={entity_id}"
        )
        assert r.status_code == 200
        results = r.json()
        assert len(results) >= 1
        assert results[0]["action"] == "delete"


@pytest.mark.asyncio
async def test_get_single_audit_log(db_session, app_client, seed_user):
    seed_user = await _make_admin(db_session, seed_user)
    entry = await AuditService.log_action(
        db_session,
        user_id=seed_user.id,
        action="update",
        entity_type="sprint",
    )

    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/audit-logs/{entry.id}")
        assert r.status_code == 200
        assert r.json()["action"] == "update"


@pytest.mark.asyncio
async def test_get_audit_log_not_found(db_session, app_client, seed_user):
    seed_user = await _make_admin(db_session, seed_user)
    fake_id = str(uuid.uuid4())
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/audit-logs/{fake_id}")
        assert r.status_code == 404
