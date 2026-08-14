"""Extra coverage tests for app.automations router and trigger service."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.automations.service import (
    _action_config,
    _execute_action,
    _generate_summary,
    _next_issue_key,
    _update_status,
    trigger_automations,
)
from app.models.approval import ApprovalRequest
from app.models.automation import AutomationRun, AutomationRule
from app.models.issue import Issue
from app.models.project import Project
from app.models.test_run import TestRun as RunModel
from app.models.user import User


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


def _make_rule(project_id: uuid.UUID, **overrides) -> AutomationRule:
    defaults = dict(
        project_id=project_id,
        name=f"rule-{uuid.uuid4().hex[:8]}",
        trigger="manual",
        action="notify_owner",
        is_active=True,
    )
    defaults.update(overrides)
    return AutomationRule(**defaults)


@pytest_asyncio.fixture
async def other_project(db_session: AsyncSession) -> Project:
    """A project owned by somebody else — seed_user has no role in it."""
    stranger = User(
        username=f"stranger-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@stranger.test",
    )
    db_session.add(stranger)
    await db_session.flush()
    project = Project(
        name="Foreign Project",
        key=f"F{uuid.uuid4().hex[:5].upper()}",
        owner_id=stranger.id,
    )
    db_session.add(project)
    await db_session.flush()
    return project


# ---------------------------------------------------------------------------
# Router: update rule
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_rule_not_found(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.put(f"/api/v1/automations/{uuid.uuid4()}", json={"name": "X"})
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_update_rule_success(db_session, app_client, seed_project):
    rule = _make_rule(seed_project.id, description="old")
    db_session.add(rule)
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.put(
            f"/api/v1/automations/{rule.id}",
            json={"name": "renamed", "is_active": False},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "renamed"
        assert body["is_active"] is False


@pytest.mark.asyncio
async def test_update_rule_forbidden(db_session, app_client, other_project):
    rule = _make_rule(other_project.id)
    db_session.add(rule)
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.put(f"/api/v1/automations/{rule.id}", json={"name": "X"})
        assert r.status_code == 403


# ---------------------------------------------------------------------------
# Router: delete rule
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_delete_rule_not_found(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.delete(f"/api/v1/automations/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_delete_rule_success(db_session, app_client, seed_project):
    rule = _make_rule(seed_project.id)
    db_session.add(rule)
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.delete(f"/api/v1/automations/{rule.id}")
        assert r.status_code == 204
    remaining = (
        await db_session.execute(select(AutomationRule))
    ).scalars().all()
    assert rule.id not in [x.id for x in remaining]


@pytest.mark.asyncio
async def test_delete_rule_forbidden(db_session, app_client, other_project):
    rule = _make_rule(other_project.id)
    db_session.add(rule)
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.delete(f"/api/v1/automations/{rule.id}")
        assert r.status_code == 403


# ---------------------------------------------------------------------------
# Router: list runs
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_runs_rule_not_found(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/automations/{uuid.uuid4()}/runs")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_list_runs_success(db_session, app_client, seed_project):
    rule = _make_rule(seed_project.id)
    db_session.add(rule)
    await db_session.flush()
    db_session.add(
        AutomationRun(
            rule_id=rule.id,
            status="success",
            event_payload="{}",
            result="ok",
            executed_at=datetime.now(UTC),
        )
    )
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/automations/{rule.id}/runs")
        assert r.status_code == 200
        body = r.json()
        assert len(body) == 1
        assert body[0]["status"] == "success"


@pytest.mark.asyncio
async def test_list_runs_forbidden(db_session, app_client, other_project):
    rule = _make_rule(other_project.id)
    db_session.add(rule)
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/automations/{rule.id}/runs")
        assert r.status_code == 403


# ---------------------------------------------------------------------------
# Router: simulate
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_simulate_rule_not_found(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/automations/{uuid.uuid4()}/simulate", json={"event_payload": "{}"}
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_simulate_active_rule(db_session, app_client, seed_project):
    rule = _make_rule(seed_project.id, action="create_issue", is_active=True)
    db_session.add(rule)
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.post(
            f"/api/v1/automations/{rule.id}/simulate", json={"event_payload": "ping"}
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "success"
        assert "manual" in body["result"]
        assert body["event_payload"] == "ping"


@pytest.mark.asyncio
async def test_simulate_inactive_rule_is_skipped(db_session, app_client, seed_project):
    rule = _make_rule(seed_project.id, is_active=False)
    db_session.add(rule)
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.post(f"/api/v1/automations/{rule.id}/simulate", json={})
        assert r.status_code == 200
        assert r.json()["status"] == "skipped"


@pytest.mark.asyncio
async def test_simulate_rule_forbidden(db_session, app_client, other_project):
    rule = _make_rule(other_project.id)
    db_session.add(rule)
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.post(f"/api/v1/automations/{rule.id}/simulate", json={})
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_list_rules_with_project_filter(db_session, app_client, seed_project):
    db_session.add(_make_rule(seed_project.id))
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/automations/?project_id={seed_project.id}")
        assert r.status_code == 200
        assert len(r.json()) == 1


@pytest.mark.asyncio
async def test_list_rules_project_filter_forbidden(db_session, app_client, other_project):
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/automations/?project_id={other_project.id}")
        assert r.status_code == 403


# ---------------------------------------------------------------------------
# Trigger service: create_issue / create_approval actions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_issue_action_requires_actor(db_session, seed_project, seed_user):
    rule = _make_rule(seed_project.id, action="create_issue")
    db_session.add(rule)
    await db_session.flush()

    runs = await trigger_automations(db_session, seed_project.id, "manual", "evt")
    assert runs[0].status == "skipped"
    assert runs[0].result == f"已跳过：{rule.name}"

    runs = await trigger_automations(
        db_session, seed_project.id, "manual", "evt", actor_id=seed_user.id
    )
    assert runs[0].status == "success"
    assert runs[0].result == f"已创建 Issue：{seed_project.key}-1"
    issues = (await db_session.execute(select(Issue))).scalars().all()
    assert len(issues) == 1
    assert issues[0].reporter_id == seed_user.id
    assert issues[0].issue_key == f"{seed_project.key}-1"


@pytest.mark.asyncio
async def test_create_approval_action_requires_actor(db_session, seed_project, seed_user):
    rule = _make_rule(seed_project.id, action="create_approval")
    db_session.add(rule)
    await db_session.flush()

    runs = await trigger_automations(db_session, seed_project.id, "manual", "evt")
    assert runs[0].status == "skipped"

    runs = await trigger_automations(
        db_session, seed_project.id, "manual", "evt", actor_id=seed_user.id
    )
    assert runs[0].status == "success"
    assert runs[0].result == "已创建审批请求"
    approvals = (await db_session.execute(select(ApprovalRequest))).scalars().all()
    assert len(approvals) == 1
    assert approvals[0].requester_id == seed_user.id


@pytest.mark.asyncio
async def test_unknown_action_returns_none(db_session, seed_project, seed_user):
    # The DB CHECK constraint forbids persisting an unknown action, so call
    # _execute_action directly with an unpersisted rule.
    rule = _make_rule(seed_project.id, action="bogus_action")
    result = await _execute_action(db_session, rule, "evt", seed_user.id)
    assert result is None


# ---------------------------------------------------------------------------
# Trigger service: _next_issue_key / _action_config
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_next_issue_key_without_project(db_session):
    key = await _next_issue_key(db_session, uuid.uuid4())
    assert key == "AUTO-1"


def test_action_config_parsing():
    rule = _make_rule(uuid.uuid4(), action="update_status")
    assert _action_config(rule) is None  # no config at all
    rule.action_config = "{not json"
    assert _action_config(rule) is None  # invalid JSON
    rule.action_config = json.dumps([1, 2, 3])
    assert _action_config(rule) is None  # valid JSON but not a dict
    rule.action_config = json.dumps({"a": 1})
    assert _action_config(rule) == {"a": 1}


# ---------------------------------------------------------------------------
# Trigger service: _update_status failure branches
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_status_failure_branches(db_session, seed_project, seed_user):
    issue = Issue(
        project_id=seed_project.id,
        issue_key=f"{seed_project.key}-99",
        summary="target",
        reporter_id=seed_user.id,
    )
    db_session.add(issue)
    await db_session.flush()

    async def run_with(config: str | None) -> str | None:
        rule = _make_rule(
            seed_project.id, action="update_status", action_config=config
        )
        return await _update_status(db_session, rule)

    assert await run_with(None) is None  # missing config
    assert await run_with(json.dumps({"entity_type": "goblin"})) is None  # unknown type
    assert (
        await run_with(
            json.dumps({"entity_type": "issue", "entity_id": "nope", "status": "open"})
        )
        is None
    )  # entity_id not a UUID
    assert (
        await run_with(
            json.dumps(
                {"entity_type": "issue", "entity_id": str(issue.id), "status": "nonsense"}
            )
        )
        is None
    )  # status not allowed
    assert (
        await run_with(
            json.dumps(
                {"entity_type": "issue", "entity_id": str(uuid.uuid4()), "status": "open"}
            )
        )
        is None
    )  # entity does not exist

    # Entity exists but belongs to a different project.
    other_issue = Issue(
        project_id=seed_project.id,
        issue_key=f"{seed_project.key}-100",
        summary="other",
        reporter_id=seed_user.id,
    )
    db_session.add(other_issue)
    await db_session.flush()
    rule = _make_rule(
        uuid.uuid4(),  # rule project differs from the entity project
        action="update_status",
        action_config=json.dumps(
            {"entity_type": "issue", "entity_id": str(other_issue.id), "status": "closed"}
        ),
    )
    assert await _update_status(db_session, rule) is None


@pytest.mark.asyncio
async def test_update_status_supports_to_status_alias(db_session, seed_project, seed_user):
    issue = Issue(
        project_id=seed_project.id,
        issue_key=f"{seed_project.key}-42",
        summary="alias target",
        reporter_id=seed_user.id,
    )
    db_session.add(issue)
    await db_session.flush()
    rule = _make_rule(
        seed_project.id,
        action="update_status",
        action_config=json.dumps(
            {"entity_type": "issue", "entity_id": str(issue.id), "to_status": "resolved"}
        ),
    )
    result = await _update_status(db_session, rule)
    assert result == "已更新 issue 状态：open->resolved"
    assert issue.status == "resolved"


# ---------------------------------------------------------------------------
# Trigger service: _generate_summary branches
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_generate_summary_writes_test_run_summary(db_session, seed_project):
    test_run = RunModel(project_id=seed_project.id, name="Nightly")
    db_session.add(test_run)
    await db_session.flush()
    rule = _make_rule(
        seed_project.id,
        action="generate_ai_summary",
        action_config=json.dumps({"entity_type": "test_run", "entity_id": str(test_run.id)}),
    )
    result = await _generate_summary(db_session, rule, "evt-payload")
    assert result == "已写入测试运行摘要"
    assert test_run.summary.startswith("自动化摘要")

    db_session.add(rule)
    await db_session.flush()
    runs = await trigger_automations(db_session, seed_project.id, "manual", "evt-payload")
    assert runs[0].status == "success"


@pytest.mark.asyncio
async def test_generate_summary_failure_branches(db_session, seed_project, other_project):
    foreign_run = RunModel(project_id=other_project.id, name="Foreign run")
    db_session.add(foreign_run)
    await db_session.flush()

    rule = _make_rule(
        seed_project.id,
        action="generate_ai_summary",
        action_config=json.dumps({"entity_type": "test_run", "entity_id": "bad-uuid"}),
    )
    assert await _generate_summary(db_session, rule, "p") is None

    rule.action_config = json.dumps(
        {"entity_type": "test_run", "entity_id": str(foreign_run.id)}
    )
    assert await _generate_summary(db_session, rule, "p") is None

    rule.action_config = json.dumps(
        {"entity_type": "test_run", "entity_id": str(uuid.uuid4())}
    )
    assert await _generate_summary(db_session, rule, "p") is None


@pytest.mark.asyncio
async def test_generate_summary_fallback_notification(db_session, seed_project):
    rule = _make_rule(seed_project.id, action="generate_ai_summary", action_config=None)
    result = await _generate_summary(db_session, rule, "evt")
    assert result == "已创建摘要通知"
