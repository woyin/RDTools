"""Tests for delivery evidence MCP tools (M05, R23)."""

import json
import uuid
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.work_item import WorkItem, WorkItemStatus
from app.models.team import MemberRole, ProjectMember
from app.models.user import User
from app.work_items.specs import ExecutableSpecCreate, replace_specs_for_work_item
from mcp_server.session import set_current_user


@pytest.fixture(autouse=True)
def _patch_db_session(db_session, monkeypatch, tmp_path):
    """Route tool sessions to the test database and artifacts to tmp storage."""

    @asynccontextmanager
    async def _fake_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    import mcp_server.tools.delivery_tools as mod
    from app.delivery import artifacts as artifacts_mod

    monkeypatch.setattr(mod, "get_db_session", _fake_session)
    monkeypatch.setattr(artifacts_mod, "STORAGE_ROOT", tmp_path / "evidence")


async def _make_item(db_session, seed_user, seed_project, *, with_specs=False) -> WorkItem:
    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        owner_id=seed_user.id,
        title="MCP evidence carrier",
        status=WorkItemStatus.in_progress.value,
    )
    db_session.add(item)
    await db_session.flush()
    if with_specs:
        await replace_specs_for_work_item(
            db_session,
            item.id,
            [
                ExecutableSpecCreate(
                    given_clause="given user",
                    when_clause="when action",
                    then_clause="then result",
                    assertion_type="regex_output",
                    assertion_payload={"pattern": "ok"},
                )
            ],
        )
    await db_session.commit()
    await db_session.refresh(item)
    return item


@pytest.mark.asyncio
async def test_task_brief_includes_structured_dod(db_session, seed_user, seed_project):
    from mcp_server.tools.delivery_tools import get_executable_task_brief

    item = await _make_item(db_session, seed_user, seed_project, with_specs=True)
    item.acceptance_criteria = "legacy acceptance remains readable"
    await db_session.commit()
    set_current_user(seed_user)
    result = await get_executable_task_brief(work_item_id=str(item.id))
    payload = json.loads(result)
    assert payload["ok"] is True
    brief = payload["task_brief"]
    assert brief["work_item"]["id"] == str(item.id)
    assert brief["work_item_revision"] == item.revision
    assert len(brief["rule_set_hash"]) == 64
    assert brief["legacy_acceptance_criteria"] == "legacy acceptance remains readable"
    assert len(brief["executable_specs"]) == 1
    assert brief["executable_specs"][0]["assertion_type"] == "regex_output"
    assert brief["executable_specs"][0]["rule_version"] == 1
    assert brief["executable_specs"][0]["assertion_payload"] == {"pattern": "ok"}
    assert brief["executable_specs"][0]["verification_method"] == "automated"
    assert brief["executable_specs"][0]["verification_unavailable_reason"] == "unsupported:regex_output"
    assert brief["dod_summary"]["total"] == 1


@pytest.mark.asyncio
@pytest.mark.ai_native_delivery
async def test_emit_evidence_creates_pending_review_artifact(db_session, seed_user, seed_project):
    from mcp_server.tools.delivery_tools import emit_delivery_evidence

    item = await _make_item(db_session, seed_user, seed_project)
    set_current_user(seed_user)
    result = await emit_delivery_evidence(
        work_item_id=str(item.id),
        diff_content="diff --git a/x.py b/x.py\n+print('hi')\n",
        commit_hash="abc123def456",
        test_summary="3 passed",
        operation_id="delivery-evidence-001",
    )
    payload = json.loads(result)
    assert payload["ok"] is True
    assert payload["artifact"]["head_revision"] == "abc123def456"
    assert payload["artifact"]["review_state"] == "pending_review"
    artifact_id = payload["artifact"]["id"]

    spec = await db_session.get(type(item), item.id)  # keep session warm
    assert spec is not None

    from sqlalchemy import select

    from app.models.delivery_artifact import DeliveryArtifact

    rows = (
        (await db_session.execute(select(DeliveryArtifact))).scalars().all()
    )
    assert len(rows) == 1
    assert rows[0].manifest["review_state"] == "pending_review"
    assert rows[0].manifest["source"] == "mcp"
    assert rows[0].manifest["test_summary"] == "3 passed"
    assert rows[0].manifest.get("passed") is not True
    assert rows[0].trust_source == "self_reported"
    assert rows[0].work_item_id == item.id
    assert rows[0].operation_id == "delivery-evidence-001"

    replay = json.loads(await emit_delivery_evidence(
        work_item_id=str(item.id),
        diff_content="diff --git a/x.py b/x.py\n+print('hi')\n",
        commit_hash="abc123def456",
        test_summary="3 passed",
        operation_id="delivery-evidence-001",
    ))
    assert replay["ok"] is True
    assert replay["artifact"]["id"] == artifact_id
    assert len((await db_session.execute(select(DeliveryArtifact))).scalars().all()) == 1

    conflict = json.loads(await emit_delivery_evidence(
        work_item_id=str(item.id),
        diff_content="different evidence",
        commit_hash="abc123def456",
        test_summary="3 passed",
        operation_id="delivery-evidence-001",
    ))
    assert conflict["ok"] is False
    assert conflict["status_code"] == 409


@pytest.mark.asyncio
async def test_emit_evidence_requires_auth(db_session, seed_user, seed_project):
    from mcp_server.session import _current_user  # noqa: F401
    from mcp_server.tools.delivery_tools import emit_delivery_evidence

    item = await _make_item(db_session, seed_user, seed_project)
    set_current_user(None)
    result = await emit_delivery_evidence(
        work_item_id=str(item.id),
        diff_content="diff",
        commit_hash="deadbeef",
        operation_id="unauthenticated-evidence",
    )
    assert "未认证" in result


@pytest.mark.asyncio
async def test_task_brief_unknown_item_is_error(db_session, seed_user):
    from mcp_server.tools.delivery_tools import get_executable_task_brief

    set_current_user(seed_user)
    result = await get_executable_task_brief(work_item_id=str(uuid.uuid4()))
    assert "错误" in result


@pytest.mark.asyncio
async def test_mcp_and_http_replay_the_same_versioned_spec_mutation(
    db_session, app_client, seed_user, seed_project
):
    import httpx

    from mcp_server.tools.delivery_tools import (
        confirm_manual_executable_spec,
        replace_executable_task_specs,
    )

    item = await _make_item(db_session, seed_user, seed_project)
    set_current_user(seed_user)
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        initial = await client.get(f"/api/v1/work-items/{item.id}/specs")
        initial_data = initial.json()
        mutation = {
            "expected_work_item_revision": initial_data["work_item_revision"],
            "expected_rule_set_hash": initial_data["rule_set_hash"],
            "operation_id": "mcp-http-shared-operation",
            "specs": [{
                "rule_id": "c4c08229-1178-43cc-96b0-8d17ea15c499",
                "given_clause": "the user is signed in",
                "when_clause": "the health endpoint is called",
                "then_clause": "the endpoint returns 200",
                "assertion_type": "api_contract",
                "assertion_payload": {"method": "GET", "path": "/health", "expected": 200},
                "verification_method": "manual",
            }],
        }
        mcp_result = json.loads(await replace_executable_task_specs(
            work_item_id=str(item.id), **mutation
        ))
        http_result = await client.put(f"/api/v1/work-items/{item.id}/specs", json=mutation)
        manual_request = {
            "expected_work_item_revision": mcp_result["spec_set"]["work_item_revision"],
            "expected_rule_set_hash": mcp_result["spec_set"]["rule_set_hash"],
            "operation_id": "mcp-http-shared-confirmation",
            "passed": True,
        }
        mcp_confirmation = json.loads(await confirm_manual_executable_spec(
            work_item_id=str(item.id),
            rule_id=mutation["specs"][0]["rule_id"],
            **manual_request,
        ))
        http_confirmation = await client.post(
            f"/api/v1/work-items/{item.id}/specs/{mutation['specs'][0]['rule_id']}/verification",
            json=manual_request,
        )

    assert mcp_result["ok"] is True
    assert http_result.status_code == 200
    assert mcp_result["spec_set"] == http_result.json()
    assert mcp_result["spec_set"]["operation_id"] == mutation["operation_id"]
    assert mcp_result["spec_set"]["work_item_revision"] == initial_data["work_item_revision"] + 1
    assert mcp_confirmation["ok"] is True
    assert http_confirmation.status_code == 200
    assert mcp_confirmation["spec_set"] == http_confirmation.json()
    assert mcp_confirmation["spec_set"]["specs"][0]["status"] == "passed"


@pytest.mark.asyncio
async def test_mcp_spec_mutation_policy_requires_project_edit_permission(
    db_session, seed_project
):
    from mcp_server.tool_policy import authorize_tool_call

    viewer = User(
        username=f"spec-viewer-{uuid.uuid4().hex[:8]}",
        email=f"spec-viewer-{uuid.uuid4().hex}@example.test",
    )
    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_project.owner_id,
        title="Read-only MCP rule target",
    )
    db_session.add_all([viewer, item])
    await db_session.flush()
    db_session.add(ProjectMember(
        project_id=seed_project.id,
        user_id=viewer.id,
        role=MemberRole.viewer.value,
    ))
    await db_session.flush()

    for tool_name in (
        "replace_executable_task_specs",
        "confirm_manual_executable_spec",
    ):
        verdict = await authorize_tool_call(
            db_session,
            viewer,
            tool_name,
            {"work_item_id": str(item.id)},
        )
        assert verdict.allowed is False
