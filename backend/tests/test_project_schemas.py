"""Tests for project overview and milestone schemas."""

import uuid
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.models.milestone import MilestoneStatus
from app.models.team import TeamRole
from app.projects.milestone_schemas import MilestoneCreate, MilestoneUpdate
from app.projects.overview_schemas import (
    ProjectOverview,
    SprintProgressItem,
    TeamLinkCreate,
    TeamLinkResponse,
)


class TestMilestoneCreate:
    def test_defaults(self):
        m = MilestoneCreate(name="M1")
        assert m.name == "M1"
        assert m.status == MilestoneStatus.open
        assert m.description is None

    def test_full(self):
        m = MilestoneCreate(name="M1", description="d", status=MilestoneStatus.completed)
        assert m.description == "d"
        assert m.status == MilestoneStatus.completed

    def test_requires_name(self):
        with pytest.raises(ValidationError):
            MilestoneCreate()


class TestMilestoneUpdate:
    def test_partial_update(self):
        m = MilestoneUpdate(name="new name")
        assert m.name == "new name"
        assert m.status is None

    def test_empty_update(self):
        m = MilestoneUpdate()
        assert m.name is None


class TestTeamLinkSchemas:
    def test_team_link_create_default_role(self):
        t = TeamLinkCreate(team_id=uuid.uuid4())
        assert t.role == TeamRole.member

    def test_team_link_create_requires_team_id(self):
        with pytest.raises(ValidationError):
            TeamLinkCreate()

    def test_team_link_response(self):
        now = datetime.now(timezone.utc)
        t = TeamLinkResponse(
            id=uuid.uuid4(), project_id=uuid.uuid4(), team_id=uuid.uuid4(),
            role=TeamRole.owner, created_at=now, updated_at=now,
        )
        assert t.role == TeamRole.owner


class TestOverviewSchemas:
    def test_sprint_progress_defaults(self):
        s = SprintProgressItem(id=uuid.uuid4(), name="S", status="active")
        assert s.total_items == 0
        assert s.done_items == 0

    def test_project_overview(self):
        o = ProjectOverview(
            project_id=uuid.uuid4(),
            work_item_counts={"task": 5},
            requirement_count=1,
            sprint_count=2,
            open_milestone_count=0,
            member_count=3,
            repository_count=0,
            pending_approval_count=0,
            active_sprints=[],
        )
        assert o.work_item_counts["task"] == 5
        assert o.active_sprints == []
