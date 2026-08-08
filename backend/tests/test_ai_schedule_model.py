"""Tests for the AIScheduleSuggestion model."""

import uuid

import pytest
from sqlalchemy import select

from app.models.ai_schedule import AIScheduleSuggestion


@pytest.mark.asyncio
async def test_create_schedule_suggestion(db_session, seed_project, seed_user):
    suggestion = AIScheduleSuggestion(
        project_id=seed_project.id,
        suggested_by=seed_user.id,
        suggestion={"move_sprint": "sprint-2"},
    )
    db_session.add(suggestion)
    await db_session.flush()
    await db_session.refresh(suggestion)

    assert suggestion.id is not None
    assert suggestion.accepted is None
    assert suggestion.feedback is None
    assert suggestion.suggestion == {"move_sprint": "sprint-2"}


@pytest.mark.asyncio
async def test_suggestion_roundtrips_dict(db_session, seed_project, seed_user):
    suggestion = AIScheduleSuggestion(
        project_id=seed_project.id,
        suggested_by=seed_user.id,
        suggestion={"reorder": [1, 2, 3], "note": "理由"},
    )
    db_session.add(suggestion)
    await db_session.flush()

    rows = (await db_session.execute(
        select(AIScheduleSuggestion).where(
            AIScheduleSuggestion.project_id == seed_project.id
        )
    )).scalars().all()
    assert len(rows) == 1
    assert rows[0].suggestion == {"reorder": [1, 2, 3], "note": "理由"}


@pytest.mark.asyncio
async def test_accepted_and_feedback(db_session, seed_project, seed_user):
    suggestion = AIScheduleSuggestion(
        project_id=seed_project.id,
        suggested_by=seed_user.id,
        suggestion={},
        accepted=True,
        feedback="looks good",
    )
    db_session.add(suggestion)
    await db_session.flush()
    await db_session.refresh(suggestion)

    assert suggestion.accepted is True
    assert suggestion.feedback == "looks good"
