"""Z1-T1: F1 adoption audit records sorted selected fields, never value bodies."""

import json
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.drafts.adoption import decide_draft
from app.ai.drafts.schemas import AIDraftDecisionRequest
from app.models.ai_draft import AIDraft, AIDraftKind
from app.models.audit_log import AuditLog
from app.models.project import Project
from app.models.user import User
from app.work_items.access import WorkItemPrincipal

# Keys written by AuditService.log_work_item_mutation's shared envelope.
_ENVELOPE_KEYS = {
    "entrypoint",
    "from_status",
    "to_status",
    "before_revision",
    "after_revision",
    "changed_fields",
    "correlation_id",
}


async def _world(db: AsyncSession, payload: dict) -> tuple[User, Project, AIDraft]:
    owner = User(
        username=f"z1-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"Z1-{uuid.uuid4().hex[:6]}",
        key=f"Z{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    draft = AIDraft(
        project_id=project.id,
        kind=AIDraftKind.intake.value,
        created_by=owner.id,
        payload=payload,
        source_ref=None,
    )
    db.add(draft)
    await db.flush()
    return owner, project, draft


async def _audit_payload(db: AsyncSession, draft_id: uuid.UUID) -> dict:
    entry = (
        await db.execute(
            select(AuditLog).where(
                AuditLog.action == "ai_draft.decision",
                AuditLog.entity_id == str(draft_id),
            )
        )
    ).scalar_one()
    assert entry.changes is not None
    return json.loads(entry.changes)


async def _decide(
    db: AsyncSession,
    principal: WorkItemPrincipal,
    draft: AIDraft,
    request: AIDraftDecisionRequest,
) -> dict:
    async def writer(db, principal, draft, request):
        return [{"id": uuid.uuid4(), "kind": draft.kind}]

    return await decide_draft(db, principal, draft.id, request, formal_writer=writer)


@pytest.mark.asyncio
async def test_decision_audit_records_sorted_selected_fields(db_session, seed_user):
    owner, _project, draft = await _world(db_session, {"title": "migrate export"})
    await _decide(
        db_session,
        WorkItemPrincipal(owner),
        draft,
        AIDraftDecisionRequest(
            decision="accept",
            expected_revision=1,
            selected_fields=["title", "acceptance_criteria", "priority"],
        ),
    )
    await db_session.commit()

    payload = await _audit_payload(db_session, draft.id)
    assert payload["selected_fields"] == ["acceptance_criteria", "priority", "title"]
    assert payload["adopted_fields_count"] == 3
    assert payload["kind"] == AIDraftKind.intake.value
    assert payload["decision"] == "accept"


@pytest.mark.asyncio
async def test_decision_audit_extra_has_no_value_bodies(db_session, seed_user):
    title_marker = "BODY-MARKER-TITLE-7d1f"
    intent_marker = "BODY-MARKER-INTENT-7d1f"
    owner, _project, draft = await _world(
        db_session,
        {"title": title_marker, "intent_summary": intent_marker},
    )
    await _decide(
        db_session,
        WorkItemPrincipal(owner),
        draft,
        AIDraftDecisionRequest(
            decision="accept",
            expected_revision=1,
            selected_fields=["title", "intent_summary"],
        ),
    )
    await db_session.commit()

    entry = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "ai_draft.decision",
                AuditLog.entity_id == str(draft.id),
            )
        )
    ).scalar_one()
    payload = json.loads(entry.changes)
    # No new/old value text reaches the audit row.
    assert title_marker not in entry.changes
    assert intent_marker not in entry.changes
    # The audit gains exactly the two agreed fields, nothing else.
    assert set(payload) - _ENVELOPE_KEYS == {
        "kind",
        "decision",
        "selected_fields",
        "adopted_fields_count",
    }
    assert payload["selected_fields"] == ["intent_summary", "title"]
    assert payload["adopted_fields_count"] == 2


@pytest.mark.asyncio
async def test_reject_audit_records_empty_selected_fields(db_session, seed_user):
    owner, _project, draft = await _world(db_session, {"title": "reject me"})
    await _decide(
        db_session,
        WorkItemPrincipal(owner),
        draft,
        AIDraftDecisionRequest(
            decision="reject",
            expected_revision=1,
            selected_fields=["title"],
        ),
    )
    await db_session.commit()

    payload = await _audit_payload(db_session, draft.id)
    assert payload["selected_fields"] == []
    assert payload["adopted_fields_count"] == 0
    assert payload["decision"] == "reject"
