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
import pytest
from pathlib import Path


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


def test_project_schema_exposes_portfolio_ownership() -> None:
    from app.projects.schemas import ProjectCreate, ProjectResponse, ProjectUpdate

    assert ProjectCreate.model_fields["portfolio_id"]
    assert ProjectUpdate.model_fields["portfolio_id"]
    assert ProjectResponse.model_fields["portfolio_id"]


def test_team_api_objects_import() -> None:
    from app.teams.router import router as teams_router
    from app.teams.schemas import TeamCreate, TeamMemberAdd, TeamResponse, TeamUpdate

    payload = TeamCreate(name="Platform Team", key="PLAT")
    assert payload.name == "Platform Team"
    assert payload.key == "PLAT"
    assert TeamUpdate(status="archived").status == "archived"
    assert TeamMemberAdd.model_fields["user_id"]
    assert TeamResponse.model_fields["id"]
    assert teams_router.prefix == "/teams"


def test_delivery_schemas_expose_work_item_links() -> None:
    from app.sprints.schemas import SprintItemCreate, SprintItemResponse, SprintItemUpdate
    from app.testing.schemas import TestCaseCreate, TestCaseGenerateRequest, TestCaseResponse

    assert TestCaseCreate.model_fields["work_item_id"]
    assert TestCaseResponse.model_fields["work_item_id"]
    assert TestCaseGenerateRequest.model_fields["work_item_id"]
    assert SprintItemCreate.model_fields["work_item_id"]
    # JR-M09: a membership's work item link is immutable — the update
    # schema only carries assignee_id/reviewer_id.
    assert "work_item_id" not in SprintItemUpdate.model_fields
    assert SprintItemResponse.model_fields["work_item_id"]


def test_requirement_schema_exposes_work_item_compatibility() -> None:
    """JR-M08: requirement data lives on the work item schemas; the legacy
    /requirements API is a 410 stub without its own schemas."""
    from app.work_items.schemas import (
        WorkItemCreate,
        WorkItemResponse,
        WorkItemUpdate,
    )

    for schema in (WorkItemCreate, WorkItemUpdate, WorkItemResponse):
        assert "requirement_kind" in schema.model_fields
        assert "business_value" in schema.model_fields
        assert "value_outcome" in schema.model_fields
        assert "value_metric" in schema.model_fields
        assert "stakeholder" in schema.model_fields

    import app.requirements.router as requirements_router_module

    assert not hasattr(requirements_router_module, "RequirementCreate")


def test_release_api_objects_import() -> None:
    from app.models.release import Release, ReleaseItem, ReleaseStatus
    from app.releases.router import router as releases_router
    from app.releases.schemas import (
        ReleaseCreate,
        ReleaseItemCreate,
        ReleaseNotesDraftRequest,
        ReleaseResponse,
    )

    assert Release.__tablename__ == "releases"
    assert ReleaseItem.__tablename__ == "release_items"
    assert ReleaseStatus.planning.value == "planning"
    assert ReleaseCreate.model_fields["project_id"]
    assert ReleaseItemCreate.model_fields["work_item_id"]
    assert ReleaseNotesDraftRequest.model_fields["include_risks"]
    assert ReleaseResponse.model_fields["id"]
    assert releases_router.prefix == "/releases"


def test_test_run_api_objects_import() -> None:
    from app.models.test_run import TestRun, TestRunResult, TestRunResultStatus, TestRunStatus
    from app.test_runs.router import router as test_runs_router
    from app.test_runs.schemas import TestRunCreate, TestRunResultCreate, TestRunResponse

    assert TestRun.__tablename__ == "test_runs"
    assert TestRunResult.__tablename__ == "test_run_results"
    assert TestRunStatus.planned.value == "planned"
    assert TestRunResultStatus.failed.value == "failed"
    assert TestRunCreate.model_fields["work_item_id"]
    assert TestRunResultCreate.model_fields["create_bug_on_failure"]
    assert TestRunResponse.model_fields["id"]
    assert test_runs_router.prefix == "/test-runs"


def test_work_item_intake_preview_schema_import() -> None:
    from app.work_items.schemas import IntakeImportRequest, IntakeImportResponse, IntakePreviewResponse

    assert IntakePreviewResponse.model_fields["ai_suggestion"]
    # R6-F01: no degradation flag; AI failures are explicit errors.
    assert "degraded" not in IntakePreviewResponse.model_fields
    assert IntakeImportRequest.model_fields["items"]
    assert IntakeImportResponse.model_fields["created"]
    assert IntakeImportResponse.model_fields["failed"]


def test_insights_api_objects_import() -> None:
    from app.insights.router import router as insights_router
    from app.insights.schemas import DeliveryInsightsResponse

    assert DeliveryInsightsResponse.model_fields["backlog_count"]
    assert DeliveryInsightsResponse.model_fields["validation_failure_count"]
    assert DeliveryInsightsResponse.model_fields["release_risk_count"]
    assert insights_router.prefix == "/insights"


def test_context_permission_defaults() -> None:
    from app.core.permissions import ContextAction, context_role_allows
    from app.models.team import TeamRole

    assert context_role_allows(TeamRole.owner.value, ContextAction.administer)
    assert context_role_allows(TeamRole.admin.value, ContextAction.edit)
    assert context_role_allows(TeamRole.member.value, ContextAction.create)
    assert not context_role_allows(TeamRole.member.value, ContextAction.administer)
    assert context_role_allows(TeamRole.viewer.value, ContextAction.view)
    assert not context_role_allows(TeamRole.viewer.value, ContextAction.edit)


def test_productization_migration_covers_core_tables() -> None:
    migration = Path("alembic/versions/20260502_0002_productization_spine.py")
    content = migration.read_text(encoding="utf-8")
    for table_name in [
        "portfolios",
        "teams",
        "work_items",
        "intake_sources",
        "releases",
        "test_runs",
    ]:
        assert table_name in content
    for column_name in ["portfolio_id", "work_item_id"]:
        assert column_name in content


def test_work_item_transition_allows_forward_flow() -> None:
    from app.work_items.service import ensure_status_transition

    ensure_status_transition(
        WorkItemStatus.needs_triage.value,
        WorkItemStatus.needs_review.value,
    )
    ensure_status_transition(
        WorkItemStatus.needs_validation.value,
        WorkItemStatus.done.value,
    )


def test_work_item_transition_rejects_done_to_in_progress() -> None:
    from app.work_items.service import ensure_status_transition

    with pytest.raises(ValueError, match="不允许从 done 流转到 in_progress"):
        ensure_status_transition(
            WorkItemStatus.done.value,
            WorkItemStatus.in_progress.value,
        )
