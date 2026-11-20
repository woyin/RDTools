"""Route registration coverage tests."""

from app.main import app


def test_full_process_modules_are_registered() -> None:
    # Nested routers can appear as wrapper objects without a path; only real
    # routes matter for this coverage check.
    route_paths = {getattr(route, "path", "") for route in app.routes}
    expected_prefixes = {
        "/api/v1/requirements",
        "/api/v1/processes",
        "/api/v1/issues",
        "/api/v1/test-cases",
        "/api/v1/test-runs",
        "/api/v1/releases",
        "/api/v1/approvals",
        "/api/v1/traceability",
        "/api/v1/analytics",
        "/api/v1/permissions",
        "/api/v1/notifications",
        "/api/v1/workflows",
        "/api/v1/automations",
        "/api/v1/ai",
    }

    missing = {
        prefix
        for prefix in expected_prefixes
        if not any(path.startswith(prefix) for path in route_paths)
    }
    assert not missing


def test_ai_workflow_routes_are_registered() -> None:
    # Z4-T4: F2 task book export and F3 acceptance evidence live on the
    # work-items router; assert the exact paths instead of a prefix.
    route_paths = {getattr(route, "path", "") for route in app.routes}
    assert {
        "/api/v1/work-items/{work_item_id}/task-book",
        "/api/v1/work-items/{work_item_id}/acceptance-evidence",
        "/api/v1/work-items/{work_item_id}/acceptance-evidence/{evidence_id}",
        "/api/v1/work-items/ai-drafts/{draft_id}/adoption-feedback",
        "/api/v1/ai/suggest-schedule",
        "/api/v1/sprints/{sprint_id}/schedule-suggestions/{suggestion_id}",
        "/api/v1/sprints/{sprint_id}/schedule-suggestions/{suggestion_id}/apply",
        "/api/v1/sprints/{sprint_id}/schedule-suggestions/{suggestion_id}/feedback",
    } <= route_paths
