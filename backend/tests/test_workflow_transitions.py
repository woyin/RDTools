"""Tests for workflow transition enforcement."""

import uuid

import pytest
import pytest_asyncio
from fastapi import HTTPException

from app.core.workflows import ensure_workflow_transition
from app.models.workflow import WorkflowEntityType, WorkflowTransition
from app.models.user import User


async def _add_transition(db, *, project_id, from_status, to_status, is_active=True, role_required=None):
    txn = WorkflowTransition(
        project_id=project_id,
        entity_type=WorkflowEntityType.work_item.value,
        name="test transition",
        from_status=from_status,
        to_status=to_status,
        is_active=is_active,
        role_required=role_required,
    )
    db.add(txn)
    await db.flush()
    return txn


@pytest.mark.asyncio
async def test_noop_when_to_status_missing(db_session, seed_user):
    # No rules needed; missing target status is a no-op.
    await ensure_workflow_transition(
        db_session, seed_user, None, WorkflowEntityType.work_item, "open", None
    )


@pytest.mark.asyncio
async def test_noop_when_same_status(db_session, seed_user):
    await ensure_workflow_transition(
        db_session, seed_user, None, WorkflowEntityType.work_item, "open", "open"
    )


@pytest.mark.asyncio
async def test_noop_when_no_rules(db_session, seed_user, seed_project):
    # No rules configured for the project -> allowed.
    await ensure_workflow_transition(
        db_session, seed_user, seed_project.id, WorkflowEntityType.work_item, "open", "done"
    )


@pytest.mark.asyncio
async def test_allows_matching_active_rule(db_session, seed_user, seed_project):
    await _add_transition(
        db_session, project_id=seed_project.id, from_status="open", to_status="done"
    )
    await ensure_workflow_transition(
        db_session, seed_user, seed_project.id, WorkflowEntityType.work_item, "open", "done"
    )


@pytest.mark.asyncio
async def test_rejects_unmatched_transition(db_session, seed_user, seed_project):
    await _add_transition(
        db_session, project_id=seed_project.id, from_status="open", to_status="in_progress"
    )
    with pytest.raises(HTTPException) as excinfo:
        await ensure_workflow_transition(
            db_session, seed_user, seed_project.id, WorkflowEntityType.work_item, "open", "done"
        )
    assert excinfo.value.status_code == 409


@pytest.mark.asyncio
async def test_inactive_rule_is_ignored(db_session, seed_user, seed_project):
    await _add_transition(
        db_session, project_id=seed_project.id, from_status="open", to_status="done", is_active=False
    )
    with pytest.raises(HTTPException):
        await ensure_workflow_transition(
            db_session, seed_user, seed_project.id, WorkflowEntityType.work_item, "open", "done"
        )


@pytest.mark.asyncio
async def test_role_required_blocks_wrong_role(db_session, seed_project):
    # A plain user with no project role should be blocked by role_required.
    user = User(
        username=f"plain-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(user)
    await db_session.flush()

    await _add_transition(
        db_session, project_id=seed_project.id, from_status="open",
        to_status="done", role_required="owner",
    )
    with pytest.raises(HTTPException) as excinfo:
        await ensure_workflow_transition(
            db_session, user, seed_project.id, WorkflowEntityType.work_item, "open", "done"
        )
    assert excinfo.value.status_code == 403


@pytest.mark.asyncio
async def test_matching_rule_any_role_allows(db_session, seed_user, seed_project):
    await _add_transition(
        db_session, project_id=seed_project.id, from_status="open",
        to_status="done", role_required="any",
    )
    await ensure_workflow_transition(
        db_session, seed_user, seed_project.id, WorkflowEntityType.work_item, "open", "done"
    )
