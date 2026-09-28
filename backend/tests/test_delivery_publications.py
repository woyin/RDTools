"""Public behavior of the durable external-publication ledger."""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from app.core.deps import get_current_user
from app.delivery.publication import (
    claim_publication_intent,
    list_publication_intents,
    record_publication_outcome,
)
from app.approvals.manifest import canonical_json, manifest_hash
from app.models.approval import ApprovalRequest
from app.models.delivery_publication import DeliveryPublicationStatus
from app.models.user import User
from app.work_items.access import WorkItemPrincipal
from tests.fixtures.publication import create_approved_publication_source


@pytest.mark.asyncio
@pytest.mark.ai_native_publication
async def test_publication_api_replays_same_intent_and_conflicts_on_changed_input(
    db_session,
    app_client,
    seed_user,
    seed_project,
):
    source = await create_approved_publication_source(db_session, seed_user, seed_project)
    request = {"operation_id": "publish-2026-09-28-01", **source}

    async with AsyncClient(
        transport=ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as client:
        first = await client.post("/api/v1/delivery/publications/", json=request)
        replay = await client.post("/api/v1/delivery/publications/", json=request)
        listing = await client.get(
            "/api/v1/delivery/publications/",
            params={"project_id": source["project_id"]},
        )
        changed = await client.post(
            "/api/v1/delivery/publications/",
            json={**request, "target_branch": "develop"},
        )

    assert first.status_code == 201, first.text
    assert replay.status_code == 201, replay.text
    assert first.json()["id"] == replay.json()["id"]
    assert first.json()["external_marker"] == replay.json()["external_marker"]
    assert first.json()["publication_branch"] == replay.json()["publication_branch"]
    assert first.json()["artifact_sha256"] == "a" * 64
    assert first.json()["workspace_tree_digest"] == "tree-v1"
    assert listing.status_code == 200, listing.text
    assert len(listing.json()) == 1
    assert changed.status_code == 409


@pytest.mark.asyncio
@pytest.mark.ai_native_publication
async def test_publication_reads_require_current_project_permission(
    db_session,
    app_client,
    seed_user,
    seed_project,
):
    source = await create_approved_publication_source(db_session, seed_user, seed_project)
    async with AsyncClient(
        transport=ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as client:
        created = await client.post(
            "/api/v1/delivery/publications/",
            json={"operation_id": "publication-auth-01", **source},
        )

    outsider = User(
        username=f"publication-outsider-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(outsider)
    await db_session.flush()

    async def current_outsider():
        return outsider

    app_client.dependency_overrides[get_current_user] = current_outsider
    async with AsyncClient(
        transport=ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as client:
        detail = await client.get(f"/api/v1/delivery/publications/{created.json()['id']}")
        listing = await client.get(
            "/api/v1/delivery/publications/",
            params={"project_id": source["project_id"]},
        )

    assert created.status_code == 201, created.text
    assert detail.status_code == 403
    assert listing.status_code == 403

    from app.core.execution_context import ExecutionScopes

    scoped_principal = WorkItemPrincipal(
        seed_user,
        ExecutionScopes(projects=frozenset({str(uuid.uuid4())})),
    )
    with pytest.raises(HTTPException) as scoped_error:
        await list_publication_intents(
            db_session,
            scoped_principal,
            project_id=uuid.UUID(source["project_id"]),
        )
    assert scoped_error.value.status_code == 404


@pytest.mark.asyncio
@pytest.mark.ai_native_publication
async def test_local_approval_does_not_create_remote_publication_intent(
    db_session,
    app_client,
    seed_user,
    seed_project,
):
    source = await create_approved_publication_source(db_session, seed_user, seed_project)
    approval = await db_session.get(ApprovalRequest, uuid.UUID(source["approval_id"]))
    assert approval is not None and approval.approval_manifest is not None
    manifest = approval.approval_manifest
    manifest["target"]["remote_publish"] = False
    approval.approval_manifest_json = canonical_json(manifest)
    approval.approval_manifest_hash = manifest_hash(manifest)
    await db_session.flush()

    async with AsyncClient(
        transport=ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/api/v1/delivery/publications/",
            json={"operation_id": "publication-local-only", **source},
        )
        listing = await client.get(
            "/api/v1/delivery/publications/",
            params={"project_id": source["project_id"]},
        )

    assert response.status_code == 409
    assert listing.status_code == 200
    assert listing.json() == []


@pytest.mark.asyncio
@pytest.mark.ai_native_publication
async def test_approved_open_pr_action_must_reference_the_artifact_coding_run(
    db_session,
    app_client,
    seed_user,
    seed_project,
):
    source = await create_approved_publication_source(db_session, seed_user, seed_project)
    approval = await db_session.get(ApprovalRequest, uuid.UUID(source["approval_id"]))
    assert approval is not None and approval.approval_manifest is not None
    manifest = approval.approval_manifest
    manifest["action"]["arguments"]["coding_agent_run_id"] = str(uuid.uuid4())
    approval.payload_json = canonical_json(
        {
            "tool": "open_pr",
            "arguments": manifest["action"]["arguments"],
        }
    )
    approval.approval_manifest_json = canonical_json(manifest)
    approval.approval_manifest_hash = manifest_hash(manifest)
    await db_session.flush()

    async with AsyncClient(
        transport=ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/api/v1/delivery/publications/",
            json={"operation_id": "publication-wrong-run", **source},
        )

    assert response.status_code == 409


@pytest.mark.asyncio
@pytest.mark.ai_native_publication
@pytest.mark.parametrize(
    "target_branch",
    ["feature/../main", "@", "release/.hidden", "feature./branch", "bad.lock/branch", "foo//bar"],
)
async def test_publication_target_branch_must_be_a_safe_git_ref(
    db_session,
    app_client,
    seed_user,
    seed_project,
    target_branch,
):
    source = await create_approved_publication_source(db_session, seed_user, seed_project)
    async with AsyncClient(
        transport=ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/api/v1/delivery/publications/",
            json={
                "operation_id": "publication-invalid-branch",
                **source,
                "target_branch": target_branch,
            },
        )
    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.ai_native_publication
async def test_unknown_and_failed_provider_outcomes_remain_distinct_and_reconcilable(
    db_session,
    app_client,
    seed_user,
    seed_project,
):
    source = await create_approved_publication_source(db_session, seed_user, seed_project)
    async with AsyncClient(
        transport=ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as client:
        created = await client.post(
            "/api/v1/delivery/publications/",
            json={"operation_id": "publication-outcome-01", **source},
        )
        assert created.status_code == 201, created.text
        intent_id = uuid.UUID(created.json()["id"])

        first_claim = await claim_publication_intent(
            db_session,
            intent_id=intent_id,
            worker_id="publisher-a",
        )
        assert first_claim is not None and first_claim.lease_token is not None
        assert first_claim.status == DeliveryPublicationStatus.pending.value
        assert first_claim.attempt_count == 1
        assert (
            await claim_publication_intent(
                db_session,
                intent_id=intent_id,
                worker_id="publisher-b",
            )
            is None
        )

        unknown = await record_publication_outcome(
            db_session,
            intent_id=intent_id,
            lease_token=first_claim.lease_token,
            outcome=DeliveryPublicationStatus.unknown,
        )
        assert unknown.status == DeliveryPublicationStatus.unknown.value
        unknown_detail = await client.get(f"/api/v1/delivery/publications/{intent_id}")
        assert unknown_detail.status_code == 200
        assert unknown_detail.json()["status"] == "unknown"
        unknown_claim = await claim_publication_intent(
            db_session,
            intent_id=intent_id,
            worker_id="reconciler-a",
        )
        assert unknown_claim is not None and unknown_claim.lease_token is not None
        failed = await record_publication_outcome(
            db_session,
            intent_id=intent_id,
            lease_token=unknown_claim.lease_token,
            outcome=DeliveryPublicationStatus.failed,
            error_code="provider_rejected",
        )
        assert failed.status == DeliveryPublicationStatus.failed.value
        assert failed.error_code == "provider_rejected"

        detail = await client.get(f"/api/v1/delivery/publications/{intent_id}")

    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == "failed"
    assert detail.json()["error_code"] == "provider_rejected"


@pytest.mark.asyncio
@pytest.mark.ai_native_publication
@pytest.mark.parametrize(
    "invalid_url",
    [
        "https://gitlab.com/example/repo/merge_requests/42",
        "https://user@github.com/example/repo/pull/42",
        "https://github.com:444/example/repo/pull/42",
        "https://github.com/example/repo/pull/42#fragment",
    ],
)
async def test_success_receipt_requires_the_repository_provider_and_active_claim(
    db_session,
    app_client,
    seed_user,
    seed_project,
    invalid_url,
):
    source = await create_approved_publication_source(db_session, seed_user, seed_project)
    async with AsyncClient(
        transport=ASGITransport(app=app_client),
        base_url="http://testserver",
    ) as client:
        created = await client.post(
            "/api/v1/delivery/publications/",
            json={"operation_id": "publication-success-01", **source},
        )
    assert created.status_code == 201, created.text

    intent_id = uuid.UUID(created.json()["id"])
    claim = await claim_publication_intent(
        db_session,
        intent_id=intent_id,
        worker_id="publisher-success",
    )
    assert claim is not None and claim.lease_token is not None
    with pytest.raises(HTTPException) as wrong_host:
        await record_publication_outcome(
            db_session,
            intent_id=intent_id,
            lease_token=claim.lease_token,
            outcome=DeliveryPublicationStatus.succeeded,
            provider_pr_id="42",
            provider_pr_url=invalid_url,
        )
    assert wrong_host.value.status_code == 422

    succeeded = await record_publication_outcome(
        db_session,
        intent_id=intent_id,
        lease_token=claim.lease_token,
        outcome=DeliveryPublicationStatus.succeeded,
        provider_pr_id="42",
        provider_pr_url="https://github.com/example/publication-repo/pull/42",
    )
    assert succeeded.status == DeliveryPublicationStatus.succeeded.value
    assert succeeded.provider_pr_id == "42"
    assert succeeded.provider_pr_url == ("https://github.com/example/publication-repo/pull/42")
    with pytest.raises(HTTPException) as stale_lease:
        await record_publication_outcome(
            db_session,
            intent_id=intent_id,
            lease_token=claim.lease_token,
            outcome=DeliveryPublicationStatus.unknown,
        )
    assert stale_lease.value.status_code == 409
