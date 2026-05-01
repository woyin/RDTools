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


def test_portfolio_api_objects_import() -> None:
    from app.portfolios.router import router as portfolios_router
    from app.portfolios.schemas import PortfolioCreate, PortfolioResponse, PortfolioUpdate

    payload = PortfolioCreate(name="Core Platform", key="CORE")
    assert payload.name == "Core Platform"
    assert payload.key == "CORE"
    assert PortfolioUpdate(status="archived").status == "archived"
    assert PortfolioResponse.model_fields["id"]
    assert portfolios_router.prefix == "/portfolios"
