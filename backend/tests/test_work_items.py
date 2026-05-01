"""Work item product spine tests."""

from app.models.portfolio import Portfolio, PortfolioStatus
from app.models.team import ProjectTeam, Team, TeamMember, TeamRole
from app.models.work_item import (
    IntakeSource,
    IntakeSourceType,
    WorkItem,
    WorkItemStatus,
    WorkItemType,
)


def test_product_spine_models_import() -> None:
    assert Portfolio.__tablename__ == "portfolios"
    assert Team.__tablename__ == "teams"
    assert TeamMember.__tablename__ == "team_members"
    assert ProjectTeam.__tablename__ == "project_teams"
    assert WorkItem.__tablename__ == "work_items"
    assert IntakeSource.__tablename__ == "intake_sources"
    assert PortfolioStatus.active.value == "active"
    assert TeamRole.member.value == "member"
    assert WorkItemType.requirement.value == "requirement"
    assert WorkItemStatus.needs_triage.value == "needs_triage"
    assert IntakeSourceType.pasted_text.value == "pasted_text"
