"""Version-one identity of the immutable input for a durable agent run."""

import hashlib
import json
import uuid

from app.models.agent_run import AgentRun
from app.models.approval import ApprovalRequest


def agent_input_hash(
    *, goal: str, context: str | None, max_steps: int,
    project_id: uuid.UUID | None, work_item_id: uuid.UUID | None,
    repository_id: uuid.UUID | None, user_id: uuid.UUID,
    context_bundle_hash: str | None = None,
    authorization_snapshot: dict | None = None,
) -> str:
    normalized = {
        "schema": 2 if context_bundle_hash is not None or authorization_snapshot is not None else 1,
        "goal": goal, "context": context, "max_steps": max_steps,
        "project_id": str(project_id) if project_id else None,
        "work_item_id": str(work_item_id) if work_item_id else None,
        "repository_id": str(repository_id) if repository_id else None,
        "user_id": str(user_id),
    }
    if context_bundle_hash is not None:
        normalized["context_bundle_hash"] = context_bundle_hash
    if authorization_snapshot is not None:
        normalized["authorization_snapshot"] = authorization_snapshot
    return hashlib.sha256(json.dumps(
        normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode()).hexdigest()


def approval_resume_input_hash(run: AgentRun, approval: ApprovalRequest) -> str:
    """Bind a queued approval resume to the exact approved action and scope."""
    normalized = {
        "schema": 1, "run_id": str(run.id), "project_id": str(run.project_id),
        "requester_id": str(run.user_id), "workspace_path": run.workspace_path,
        "approval_id": str(approval.id), "approver_id": str(approval.approver_id),
        "decided_at": approval.decided_at.isoformat() if approval.decided_at else None,
        "payload_json": approval.payload_json, "description": approval.description,
    }
    return hashlib.sha256(json.dumps(
        normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode()).hexdigest()
