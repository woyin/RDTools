"""Valid approved publication inputs for delivery-ledger boundary tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from app.approvals.manifest import canonical_json, manifest_hash
from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.coding_agent_run import CodingAgentRun
from app.models.delivery_artifact import DeliveryArtifact
from app.models.project import Project
from app.models.repository import Repository
from app.models.user import User


async def create_approved_publication_source(db, user: User, project: Project) -> dict:
    """Create a fully linked trusted snapshot and a remotely approved manifest."""
    repository = Repository(
        project_id=project.id,
        name="publication-repo",
        url="https://github.com/example/publication-repo.git",
        default_branch="main",
    )
    db.add(repository)
    await db.flush()

    agent_run = AgentRun(
        project_id=project.id,
        user_id=user.id,
        goal="publish the approved change",
        status=AgentRunStatus.completed.value,
        input_version="input-v1",
    )
    db.add(agent_run)
    await db.flush()

    coding_run = CodingAgentRun(
        project_id=project.id,
        repository_id=repository.id,
        user_id=user.id,
        parent_run_id=agent_run.id,
        input_version="input-v1",
        agent_name="publication-test-agent",
        prompt="create an approved change",
        workspace_path="/tmp/publication-test-workspace",
        status="completed",
    )
    db.add(coding_run)
    await db.flush()

    artifact = DeliveryArtifact(
        project_id=project.id,
        run_id=coding_run.id,
        repository_id=repository.id,
        input_version="input-v1",
        created_by=user.id,
        trust_source="trusted_runner",
        kind="change_snapshot",
        sha256="a" * 64,
        size_bytes=12,
        storage_path="/tmp/publication-test-artifact",
        target_tree="tree-v1",
        head_revision="head-v1",
        attempt=1,
    )
    db.add(artifact)
    await db.flush()

    decided_at = datetime.now(UTC).replace(tzinfo=None)
    manifest = {
        "version": 1,
        "policy_version": "agent-tool-approval/v1",
        "run_id": str(agent_run.id),
        "project_id": str(project.id),
        "work_item_id": None,
        "input_version": "input-v1",
        "context_bundle_id": None,
        "context_bundle_hash": None,
        "action": {
            "tool": "open_pr",
            "arguments": {
                "project_id": str(project.id),
                "title": "Approved publication",
                "coding_agent_run_id": str(coding_run.id),
            },
        },
        "target": {
            "project_id": str(project.id),
            "repository_id": str(repository.id),
            "branch": "main",
            "default_branch": "main",
            "remote_publish": True,
        },
        "artifact": {
            "id": str(artifact.id),
            "run_id": str(coding_run.id),
            "attempt": 1,
            "repository_id": str(repository.id),
            "input_version": "input-v1",
            "trust_source": "trusted_runner",
            "kind": "change_snapshot",
            "sha256": artifact.sha256,
            "target_tree": "tree-v1",
        },
        "tree_digest": "tree-v1",
        "review_id": None,
        "review_snapshot_id": None,
        "approved_by": str(user.id),
        "approved_at": decided_at.isoformat(),
    }
    payload = {"tool": "open_pr", "arguments": manifest["action"]["arguments"]}
    approval = ApprovalRequest(
        project_id=project.id,
        entity_type="custom",
        entity_id=agent_run.id,
        title="Approved publication",
        status=ApprovalStatus.approved.value,
        requester_id=user.id,
        approver_id=user.id,
        decided_at=decided_at,
        payload_json=json.dumps(payload),
        approval_manifest_json=canonical_json(manifest),
        approval_manifest_hash=manifest_hash(manifest),
    )
    db.add(approval)
    await db.flush()
    agent_run.approval_request_id = approval.id
    await db.flush()
    return {
        "project_id": str(project.id),
        "repository_id": str(repository.id),
        "artifact_id": str(artifact.id),
        "approval_id": str(approval.id),
        "target_branch": "main",
    }
