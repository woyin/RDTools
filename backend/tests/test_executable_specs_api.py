"""Public API contract for versioned executable work-item specs (I02)."""

import uuid

import httpx
import pytest

from app.models.work_item import WorkItem
from app.models.project import Project
from app.models.team import MemberRole, ProjectMember
from app.models.user import User, UserKind
from app.work_items.specs import ExecutableSpecCreate, replace_specs_for_work_item


@pytest.mark.asyncio
async def test_read_spec_set_returns_parent_revision_digest_and_legacy_text(
    app_client, db_session, seed_user, seed_project
):
    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        title="Versioned specification",
        acceptance_criteria="旧版验收说明仍可读取",
    )
    db_session.add(item)
    await db_session.flush()
    await replace_specs_for_work_item(
        db_session,
        item.id,
        [
            ExecutableSpecCreate(
                rule_id=uuid.UUID("d27a954e-40b3-4fb4-88ed-b0f7e20d9c6e"),
                given_clause="用户已登录",
                when_clause="请求健康状态",
                then_clause="返回 200",
                assertion_type="regex_output",
                assertion_payload={"pattern": "^ok$"},
                verification_method="automated",
            )
        ],
    )
    await db_session.commit()
    await db_session.refresh(item)

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(f"/api/v1/work-items/{item.id}/specs")

    assert response.status_code == 200
    payload = response.json()
    assert payload["work_item_revision"] == item.revision
    assert len(payload["rule_set_hash"]) == 64
    assert payload["legacy_acceptance_criteria"] == "旧版验收说明仍可读取"
    assert payload["specs"][0]["rule_version"] == 1
    assert payload["specs"][0]["assertion_payload"] == {"pattern": "^ok$"}
    assert payload["specs"][0]["verification_unavailable_reason"] == "unsupported:regex_output"


@pytest.mark.asyncio
async def test_replace_specs_advances_item_revision_and_audits_one_mutation(
    app_client, db_session, seed_user, seed_project
):
    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        title="Replaceable specification",
        acceptance_criteria="legacy acceptance",
    )
    db_session.add(item)
    seed_user.role = "admin"
    await db_session.commit()
    await db_session.refresh(item)
    await db_session.refresh(seed_user)

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        initial = await client.get(f"/api/v1/work-items/{item.id}/specs")
        assert initial.status_code == 200
        initial_data = initial.json()
        rule_id = "de88e38a-51e9-46ad-9e33-2ea536553b25"
        replaced = await client.put(
            f"/api/v1/work-items/{item.id}/specs",
            json={
                "expected_work_item_revision": initial_data["work_item_revision"],
                "expected_rule_set_hash": initial_data["rule_set_hash"],
                "operation_id": "replace-rule-set-v1",
                "specs": [
                    {
                        "rule_id": rule_id,
                        "given_clause": "a valid request",
                        "when_clause": "the health endpoint is called",
                        "then_clause": "the API returns 200",
                        "assertion_type": "api_contract",
                        "assertion_payload": {"method": "GET", "path": "/health", "expected": 200},
                        "verification_method": "manual",
                    }
                ],
            },
        )
        audits = await client.get(
            "/api/v1/audit-logs/",
            params={"action": "work_item.specs_replace", "entity_id": str(item.id)},
        )

    assert replaced.status_code == 200
    payload = replaced.json()
    assert payload["work_item_revision"] == initial_data["work_item_revision"] + 1
    assert payload["rule_set_hash"] != initial_data["rule_set_hash"]
    assert payload["legacy_acceptance_criteria"] == "legacy acceptance"
    assert payload["specs"][0]["rule_id"] == rule_id
    assert payload["specs"][0]["rule_version"] == 1
    assert audits.status_code == 200
    assert len(audits.json()) == 1
    assert '"operation_id": "replace-rule-set-v1"' in audits.json()[0]["changes"]


@pytest.mark.asyncio
async def test_manual_verification_is_versioned_audited_and_idempotent(
    app_client, db_session, seed_user, seed_project
):
    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        title="Manually verifiable specification",
    )
    rule_id = uuid.UUID("78c09798-4dc7-4de1-9f86-e54c52643973")
    db_session.add(item)
    seed_user.role = "admin"
    await db_session.flush()
    await replace_specs_for_work_item(
        db_session,
        item.id,
        [ExecutableSpecCreate(
            rule_id=rule_id,
            then_clause="a reviewer confirms the behavior",
            assertion_type="manual_observation",
            assertion_payload={"instructions": "check the accepted behavior"},
            verification_method="manual",
        )],
    )
    await db_session.commit()

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        before = (await client.get(f"/api/v1/work-items/{item.id}/specs")).json()
        request = {
            "expected_work_item_revision": before["work_item_revision"],
            "expected_rule_set_hash": before["rule_set_hash"],
            "operation_id": "manual-check-001",
            "passed": True,
        }
        confirmed = await client.post(
            f"/api/v1/work-items/{item.id}/specs/{rule_id}/verification", json=request
        )
        replay = await client.post(
            f"/api/v1/work-items/{item.id}/specs/{rule_id}/verification", json=request
        )
        reused_key = await client.post(
            f"/api/v1/work-items/{item.id}/specs/{rule_id}/verification",
            json={**request, "passed": False},
        )
        audits = await client.get(
            "/api/v1/audit-logs/",
            params={"action": "work_item.spec.manual_verification", "entity_id": str(item.id)},
        )

    assert confirmed.status_code == 200
    payload = confirmed.json()
    assert payload["work_item_revision"] == before["work_item_revision"] + 1
    assert payload["rule_set_hash"] == before["rule_set_hash"]
    assert payload["specs"][0]["status"] == "passed"
    assert payload["specs"][0]["last_verified_at"] is not None
    assert replay.status_code == 200
    assert replay.json() == payload
    assert reused_key.status_code == 409
    assert audits.status_code == 200
    assert len(audits.json()) == 1


@pytest.mark.asyncio
async def test_stale_item_revision_rejects_spec_replacement_without_partial_write(
    app_client, db_session, seed_user, seed_project
):
    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        title="Concurrent specification",
    )
    seed_user.role = "admin"
    db_session.add(item)
    await db_session.commit()

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        before = (await client.get(f"/api/v1/work-items/{item.id}/specs")).json()
        changed = await client.put(
            f"/api/v1/work-items/{item.id}",
            json={"description": "another writer", "expected_revision": before["work_item_revision"]},
        )
        assert changed.status_code == 200
        stale = await client.put(
            f"/api/v1/work-items/{item.id}/specs",
            json={
                "expected_work_item_revision": before["work_item_revision"],
                "expected_rule_set_hash": before["rule_set_hash"],
                "operation_id": "stale-spec-replacement",
                "specs": [{"then_clause": "a stale acceptance result"}],
            },
        )
        after = await client.get(f"/api/v1/work-items/{item.id}/specs")
        audits = await client.get(
            "/api/v1/audit-logs/",
            params={"action": "work_item.specs_replace", "entity_id": str(item.id)},
        )

    assert stale.status_code == 409
    assert after.status_code == 200
    assert after.json()["work_item_revision"] == before["work_item_revision"] + 1
    assert after.json()["specs"] == []
    assert audits.status_code == 200
    assert audits.json() == []


@pytest.mark.asyncio
async def test_spec_writes_reject_read_only_and_cross_project_identities(
    app_client, db_session, seed_user, seed_project
):
    from app.core.deps import get_current_user

    readonly = User(
        username=f"viewer-{uuid.uuid4().hex[:8]}",
        email=f"viewer-{uuid.uuid4().hex[:8]}@example.test",
    )
    foreign_owner = User(
        username=f"foreign-{uuid.uuid4().hex[:8]}",
        email=f"foreign-{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add_all([readonly, foreign_owner])
    await db_session.flush()
    db_session.add(ProjectMember(
        project_id=seed_project.id,
        user_id=readonly.id,
        role=MemberRole.viewer.value,
    ))
    foreign_project = Project(
        name=f"Foreign-{uuid.uuid4().hex[:6]}",
        key=f"F{uuid.uuid4().hex[:6].upper()}",
        owner_id=foreign_owner.id,
    )
    db_session.add(foreign_project)
    await db_session.flush()
    own_item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        title="Read-only target",
    )
    foreign_item = WorkItem(
        project_id=foreign_project.id,
        reporter_id=foreign_owner.id,
        title="Cross-project target",
    )
    db_session.add_all([own_item, foreign_item])
    await db_session.commit()

    async def current_readonly_user():
        return readonly

    async def current_seed_user():
        return seed_user

    async def current_foreign_owner():
        return foreign_owner

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        app_client.dependency_overrides[get_current_user] = current_readonly_user
        readonly_result = await client.put(
            f"/api/v1/work-items/{own_item.id}/specs",
            json={
                "expected_work_item_revision": 1,
                "expected_rule_set_hash": "0" * 64,
                "operation_id": "viewer-must-not-write",
                "specs": [],
            },
        )
        app_client.dependency_overrides[get_current_user] = current_seed_user
        cross_project_result = await client.put(
            f"/api/v1/work-items/{foreign_item.id}/specs",
            json={
                "expected_work_item_revision": 1,
                "expected_rule_set_hash": "0" * 64,
                "operation_id": "foreign-project-must-not-write",
                "specs": [],
            },
        )
        app_client.dependency_overrides[get_current_user] = current_foreign_owner
        unchanged = await client.get(f"/api/v1/work-items/{foreign_item.id}/specs")

    assert readonly_result.status_code == 403
    assert cross_project_result.status_code == 403
    assert unchanged.status_code == 200
    assert unchanged.json()["work_item_revision"] == 1
    assert unchanged.json()["specs"] == []


@pytest.mark.asyncio
async def test_automated_spec_cannot_be_marked_passed_by_manual_api(
    app_client, db_session, seed_user, seed_project
):
    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        title="Automated spec receipt boundary",
    )
    rule_id = uuid.UUID("5b641483-39ad-4d27-b651-cab71e1750dd")
    db_session.add(item)
    await db_session.flush()
    await replace_specs_for_work_item(
        db_session,
        item.id,
        [ExecutableSpecCreate(
            rule_id=rule_id,
            then_clause="output matches the contract",
            assertion_type="regex_output",
            assertion_payload={"pattern": "^ok$"},
            verification_method="automated",
        )],
    )
    await db_session.commit()

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        before = (await client.get(f"/api/v1/work-items/{item.id}/specs")).json()
        rejected = await client.post(
            f"/api/v1/work-items/{item.id}/specs/{rule_id}/verification",
            json={
                "expected_work_item_revision": before["work_item_revision"],
                "expected_rule_set_hash": before["rule_set_hash"],
                "operation_id": "agent-claims-automated-pass",
                "passed": True,
            },
        )
        after = (await client.get(f"/api/v1/work-items/{item.id}/specs")).json()

    assert rejected.status_code == 422
    assert after["work_item_revision"] == before["work_item_revision"]
    assert after["specs"][0]["status"] == "unverified"


@pytest.mark.asyncio
async def test_agent_identity_cannot_submit_a_manual_confirmation(
    app_client, db_session, seed_user, seed_project
):
    from app.core.deps import get_current_user

    agent = User(
        username=f"spec-agent-{uuid.uuid4().hex[:8]}",
        email=f"spec-agent-{uuid.uuid4().hex}@example.test",
        user_kind=UserKind.agent.value,
    )
    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        title="Manual confirmation must stay human",
    )
    rule_id = uuid.UUID("197eecb6-66a8-4945-8c0c-078811f5e1ba")
    db_session.add_all([agent, item])
    await db_session.flush()
    db_session.add(ProjectMember(
        project_id=seed_project.id,
        user_id=agent.id,
        role=MemberRole.admin.value,
    ))
    await replace_specs_for_work_item(
        db_session,
        item.id,
        [ExecutableSpecCreate(
            rule_id=rule_id,
            then_clause="a human reviewer observes the behavior",
            verification_method="manual",
        )],
    )
    await db_session.commit()

    async def current_agent():
        return agent

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        app_client.dependency_overrides[get_current_user] = current_agent
        before = (await client.get(f"/api/v1/work-items/{item.id}/specs")).json()
        result = await client.post(
            f"/api/v1/work-items/{item.id}/specs/{rule_id}/verification",
            json={
                "expected_work_item_revision": before["work_item_revision"],
                "expected_rule_set_hash": before["rule_set_hash"],
                "operation_id": "agent-cannot-human-confirm",
                "passed": True,
            },
        )
        app_client.dependency_overrides[get_current_user] = lambda: seed_user
        after = (await client.get(f"/api/v1/work-items/{item.id}/specs")).json()

    assert result.status_code == 403
    assert after["work_item_revision"] == before["work_item_revision"]
    assert after["specs"][0]["status"] == "unverified"
