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
    _project_key,
    _update_status,
    trigger_automations,
)
from app.models.approval import ApprovalRequest
from app.models.automation import AutomationRun, AutomationRule
from app.models.legacy_id_map import LegacyIdMap
from app.models.project import Project
from app.models.test_run import TestRun as RunModel
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemKeyAlias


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
    # JR-M06: create_issue now creates a bug-type work item.
    assert runs[0].result == f"已创建缺陷工作事项：{seed_project.key}-1"
    bugs = (
        await db_session.execute(select(WorkItem).where(WorkItem.type == "bug"))
    ).scalars().all()
    assert len(bugs) == 1
    assert bugs[0].reporter_id == seed_user.id
    assert bugs[0].number == 1
    alias = (
        await db_session.execute(
            select(WorkItemKeyAlias).where(WorkItemKeyAlias.work_item_id == bugs[0].id)
        )
    ).scalars().all()
    assert [a.key for a in alias] == [f"{seed_project.key}-1"]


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
# Trigger service: _project_key / _action_config
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_project_key_without_project(db_session):
    key = await _project_key(db_session, uuid.uuid4())
    assert key == "AUTO"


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
    item = WorkItem(
        project_id=seed_project.id,
        type="bug",
        title="target",
        status="needs_triage",
        reporter_id=seed_user.id,
    )
    db_session.add(item)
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
                {"entity_type": "issue", "entity_id": str(item.id), "status": "nonsense"}
            )
        )
        is None
    )  # legacy status not in the M05 mapping
    assert (
        await run_with(
            json.dumps(
                {"entity_type": "issue", "entity_id": str(uuid.uuid4()), "status": "open"}
            )
        )
        is None
    )  # no legacy_id_map row for that issue id

    # Entity exists but belongs to a different project.
    other_item = WorkItem(
        project_id=seed_project.id,
        type="bug",
        title="other",
        status="needs_triage",
        reporter_id=seed_user.id,
    )
    db_session.add(other_item)
    await db_session.flush()
    rule = _make_rule(
        uuid.uuid4(),  # rule project differs from the entity project
        action="update_status",
        action_config=json.dumps(
            {"entity_type": "work_item", "entity_id": str(other_item.id), "status": "closed"}
        ),
    )
    assert await _update_status(db_session, rule) is None


@pytest.mark.asyncio
async def test_update_status_supports_to_status_alias(db_session, seed_project, seed_user):
    item = WorkItem(
        project_id=seed_project.id,
        type="bug",
        title="alias target",
        status="needs_triage",
        reporter_id=seed_user.id,
    )
    db_session.add(item)
    await db_session.flush()
    legacy_issue_id = uuid.uuid4()
    db_session.add(
        LegacyIdMap(
            entity_type="issue",
            legacy_id=legacy_issue_id,
            work_item_id=item.id,
        )
    )
    await db_session.flush()
    rule = _make_rule(
        seed_project.id,
        action="update_status",
        action_config=json.dumps(
            {"entity_type": "issue", "entity_id": str(legacy_issue_id), "to_status": "in_progress"}
        ),
    )
    # JR-M06: the legacy alias maps onto the M05 vocabulary and the change
    # goes through the governed work-item path (needs_triage -> in_progress
    # is a legal default-workflow transition).
    result = await _update_status(db_session, rule)
    assert result == "已更新 work_item 状态：needs_triage->in_progress"
    await db_session.refresh(item)
    assert item.status == "in_progress"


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


# --- A15: automations use governed work item operations -----------------------


async def _seed_status_rule(db_session, seed_project, *, entity_id, to_status):
    from app.models.automation import AutomationAction, AutomationRule

    rule = AutomationRule(
        project_id=seed_project.id,
        name=f"move item {uuid.uuid4().hex[:4]}",
        trigger="manual",
        action=AutomationAction.update_status.value,
        action_config=json.dumps({
            "entity_type": "work_item",
            "entity_id": str(entity_id),
            "status": to_status,
        }),
        is_active=True,
    )
    db_session.add(rule)
    await db_session.flush()
    return rule


async def _work_item(db_session, seed_user, seed_project, *, status):
    from app.models.work_item import WorkItem

    item = WorkItem(
        title=f"Auto target {uuid.uuid4().hex[:6]}",
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        status=status,
    )
    db_session.add(item)
    await db_session.flush()
    return item


@pytest.mark.asyncio
async def test_automation_work_item_transition_via_use_case(
    db_session, seed_user, seed_project
):
    """合规流转成功，且经共享用例（审计 entrypoint=automation、revision+1）。"""
    import json as _json

    from app.automations.service import trigger_automations
    from app.models.audit_log import AuditLog

    item = await _work_item(db_session, seed_user, seed_project, status="needs_triage")
    await _seed_status_rule(db_session, seed_project, entity_id=item.id, to_status="needs_review")

    runs = await trigger_automations(
        db_session, seed_project.id, "manual", "{}"
    )
    assert runs[0].status == "success"
    await db_session.refresh(item)
    assert item.status == "needs_review"
    assert item.revision == 2

    entry = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "work_item.status_change",
                AuditLog.entity_id == str(item.id),
            )
        )
    ).scalar_one()
    assert entry.actor_type == "system"
    assert _json.loads(entry.changes)["entrypoint"] == "automation"


@pytest.mark.asyncio
async def test_automation_cannot_bypass_workflow(db_session, seed_user, seed_project):
    """非法流转不伪装成功：run 标 skipped（result 给出原因），状态不变。"""
    from app.automations.service import trigger_automations

    item = await _work_item(db_session, seed_user, seed_project, status="closed")
    await _seed_status_rule(db_session, seed_project, entity_id=item.id, to_status="in_progress")

    runs = await trigger_automations(
        db_session, seed_project.id, "manual", "{}"
    )
    await db_session.refresh(item)
    assert item.status == "closed"
    # 业务拒绝可见：run 失败并携带原因，不伪装成功。
    assert runs[0].status == "failed"
    assert "失败" in runs[0].result


@pytest.mark.asyncio
async def test_automation_cannot_touch_other_project_item(
    db_session, seed_user, seed_project
):
    from app.automations.service import trigger_automations
    from app.models.project import Project

    foreign_project = Project(
        name=f"Auto-F-{uuid.uuid4().hex[:6]}",
        key=f"AF{uuid.uuid4().hex[:5].upper()}",
        owner_id=seed_user.id,
    )
    db_session.add(foreign_project)
    await db_session.flush()
    item = await _work_item(db_session, seed_user, foreign_project, status="needs_triage")
    await _seed_status_rule(db_session, seed_project, entity_id=item.id, to_status="needs_review")

    runs = await trigger_automations(
        db_session, seed_project.id, "manual", "{}"
    )
    await db_session.refresh(item)
    assert item.status == "needs_triage"  # 跨项目事项不被触碰
    assert runs[0].status == "skipped"


@pytest.mark.asyncio
async def test_recursive_trigger_is_suppressed(db_session, seed_user, seed_project, monkeypatch):
    """同 (project, trigger) 的递归触发被阻止，避免无限循环。"""
    from app.automations.service import trigger_automations

    call_count = {"n": 0}

    import app.automations.service as automations_mod

    async def counting_execute(db, rule, payload, actor_id):
        call_count["n"] += 1
        if call_count["n"] == 1:
            # The first rule's action re-fires the same trigger recursively.
            await trigger_automations(
                db, seed_project.id, "manual", "{}"
            )
        return "done"

    monkeypatch.setattr(automations_mod, "_execute_action", counting_execute)

    from app.models.automation import AutomationAction, AutomationRule

    for _ in range(2):
        db_session.add(AutomationRule(
            project_id=seed_project.id,
            name=f"rule {uuid.uuid4().hex[:4]}",
            trigger="manual",
            action=AutomationAction.notify_owner.value,
            is_active=True,
        ))
    await db_session.flush()

    runs = await trigger_automations(
        db_session, seed_project.id, "manual", "{}"
    )
    # The recursive re-entry was suppressed: only the 2 top-level rules ran.
    assert call_count["n"] == 2
    assert len(runs) == 2
