"""Extra unit tests for app.dashboards.service: CRUD paths and live widget data."""

import json
import uuid

import pytest

from app.dashboards.schemas import (
    DashboardCreate,
    DashboardUpdate,
    DashboardWidgetCreate,
    DashboardWidgetUpdate,
)
from app.dashboards.service import DashboardService
from app.models.dashboard import DashboardWidget
from app.models.work_item import WorkItem


@pytest.fixture
def service(db_session):
    return DashboardService(db_session)


async def _make_dashboard(service, user_id, project_id=None, name="Dash"):
    return await service.create_dashboard(
        DashboardCreate(name=name, project_id=project_id), user_id
    )


async def _add_widget(service, dashboard, user_id, widget_type, title="W", config=None):
    return await service.add_widget(
        dashboard.id,
        DashboardWidgetCreate(widget_type=widget_type, title=title, config=config),
        user_id,
    )


async def _seed_work_items(db, project_id):
    items = [
        WorkItem(project_id=project_id, title="Bug one", status="done", type="bug", priority="high"),
        WorkItem(project_id=project_id, title="Task two", status="in_progress", type="task", priority="low"),
        WorkItem(project_id=project_id, title="Bug three", status="needs_triage", type="bug", priority="high"),
    ]
    for item in items:
        db.add(item)
    await db.flush()
    return items


# ---------------------------------------------------------------------------
# CRUD happy paths
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_dashboard_crud_lifecycle(service, seed_user, seed_project):
    dash = await service.create_dashboard(
        DashboardCreate(
            name="Main", project_id=seed_project.id, is_shared=True, layout='{"cols": 2}'
        ),
        seed_user.id,
    )
    assert dash.name == "Main"
    assert dash.widgets == []

    listed = await service.list_dashboards(seed_user.id)
    assert any(d.id == dash.id for d in listed)

    listed_proj = await service.list_dashboards(seed_user.id, project_id=seed_project.id)
    assert any(d.id == dash.id for d in listed_proj)
    assert await service.list_dashboards(seed_user.id, project_id=uuid.uuid4()) == []

    fetched = await service.get_dashboard(dash.id, seed_user.id)
    assert fetched is not None and fetched.id == dash.id
    assert await service.get_dashboard(dash.id, uuid.uuid4()) is None
    assert await service.get_dashboard(uuid.uuid4(), seed_user.id) is None

    updated = await service.update_dashboard(
        dash.id, DashboardUpdate(name="Renamed", is_shared=False), seed_user.id
    )
    assert updated is not None
    assert updated.name == "Renamed"
    assert updated.is_shared is False

    widget = await service.add_widget(
        dash.id, DashboardWidgetCreate(title="W1"), seed_user.id
    )
    assert widget is not None and widget.dashboard_id == dash.id

    widgets = await service.list_widgets(dash.id, seed_user.id)
    assert widgets is not None and [w.id for w in widgets] == [widget.id]

    updated_widget = await service.update_widget(
        dash.id, widget.id, DashboardWidgetUpdate(title="W1x", width=6), seed_user.id
    )
    assert updated_widget is not None
    assert updated_widget.title == "W1x"
    assert updated_widget.width == 6

    assert await service.delete_widget(dash.id, widget.id, seed_user.id) is True
    assert await service.list_widgets(dash.id, seed_user.id) == []

    assert await service.delete_dashboard(dash.id, seed_user.id) is True
    assert await service.get_dashboard(dash.id, seed_user.id) is None


# ---------------------------------------------------------------------------
# Not-found / guard branches
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_dashboard_not_found(service, seed_user):
    assert (
        await service.update_dashboard(uuid.uuid4(), DashboardUpdate(name="x"), seed_user.id)
        is None
    )


@pytest.mark.asyncio
async def test_delete_dashboard_not_found(service, seed_user):
    assert await service.delete_dashboard(uuid.uuid4(), seed_user.id) is False


@pytest.mark.asyncio
async def test_add_widget_dashboard_not_found(service, seed_user):
    assert (
        await service.add_widget(uuid.uuid4(), DashboardWidgetCreate(title="W"), seed_user.id)
        is None
    )


@pytest.mark.asyncio
async def test_list_widgets_dashboard_not_found(service, seed_user):
    assert await service.list_widgets(uuid.uuid4(), seed_user.id) is None


@pytest.mark.asyncio
async def test_update_widget_dashboard_not_found(service, seed_user):
    assert (
        await service.update_widget(
            uuid.uuid4(), uuid.uuid4(), DashboardWidgetUpdate(title="x"), seed_user.id
        )
        is None
    )


@pytest.mark.asyncio
async def test_update_widget_not_found(service, seed_user):
    dash = await _make_dashboard(service, seed_user.id)
    assert (
        await service.update_widget(
            dash.id, uuid.uuid4(), DashboardWidgetUpdate(title="x"), seed_user.id
        )
        is None
    )


@pytest.mark.asyncio
async def test_delete_widget_dashboard_not_found(service, seed_user):
    assert await service.delete_widget(uuid.uuid4(), uuid.uuid4(), seed_user.id) is False


@pytest.mark.asyncio
async def test_delete_widget_not_found(service, seed_user):
    dash = await _make_dashboard(service, seed_user.id)
    assert await service.delete_widget(dash.id, uuid.uuid4(), seed_user.id) is False


@pytest.mark.asyncio
async def test_get_widget_data_dashboard_not_found(service, seed_user):
    assert await service.get_widget_data(uuid.uuid4(), uuid.uuid4(), seed_user.id) is None


@pytest.mark.asyncio
async def test_get_widget_data_widget_not_found(service, seed_user):
    dash = await _make_dashboard(service, seed_user.id)
    assert await service.get_widget_data(dash.id, uuid.uuid4(), seed_user.id) is None


@pytest.mark.asyncio
async def test_widget_data_requires_project(service, seed_user):
    dash = await _make_dashboard(service, seed_user.id)  # no project scope
    widget = await _add_widget(service, dash, seed_user.id, "chart_number")
    payload = await service.get_widget_data(dash.id, widget.id, seed_user.id)
    assert payload is not None
    assert payload["data"]["error"] == "Project scope is required for live widget data"


# ---------------------------------------------------------------------------
# Live widget data by type
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_widget_data_chart_number_with_status_filter(
    service, db_session, seed_user, seed_project
):
    await _seed_work_items(db_session, seed_project.id)
    dash = await _make_dashboard(service, seed_user.id, project_id=seed_project.id)
    widget = await _add_widget(
        service,
        dash,
        seed_user.id,
        "chart_number",
        config=json.dumps({"status": "done", "label": "Done items"}),
    )
    payload = await service.get_widget_data(dash.id, widget.id, seed_user.id)
    assert payload["widget_id"] == str(widget.id)
    assert payload["widget_type"] == "chart_number"
    assert payload["data"] == {"value": 1, "label": "Done items"}


@pytest.mark.asyncio
async def test_widget_data_invalid_json_config_falls_back(
    service, db_session, seed_user, seed_project
):
    await _seed_work_items(db_session, seed_project.id)
    dash = await _make_dashboard(service, seed_user.id, project_id=seed_project.id)
    widget = await _add_widget(
        service, dash, seed_user.id, "chart_number", config="{not-valid-json"
    )
    payload = await service.get_widget_data(dash.id, widget.id, seed_user.id)
    assert payload["data"] == {"value": 3, "label": "Total"}


@pytest.mark.asyncio
async def test_widget_data_chart_line_and_area(
    service, db_session, seed_user, seed_project
):
    await _seed_work_items(db_session, seed_project.id)
    dash = await _make_dashboard(service, seed_user.id, project_id=seed_project.id)
    for widget_type in ("chart_line", "chart_area"):
        widget = await _add_widget(
            service, dash, seed_user.id, widget_type, config=json.dumps({"days": 30})
        )
        payload = await service.get_widget_data(dash.id, widget.id, seed_user.id)
        series = payload["data"]["series"]
        assert sum(point["value"] for point in series) == 3
        assert all("date" in point for point in series)


@pytest.mark.asyncio
async def test_widget_data_chart_bar_groupings(
    service, db_session, seed_user, seed_project
):
    await _seed_work_items(db_session, seed_project.id)
    dash = await _make_dashboard(service, seed_user.id, project_id=seed_project.id)

    widget = await _add_widget(service, dash, seed_user.id, "chart_bar")
    payload = await service.get_widget_data(dash.id, widget.id, seed_user.id)
    by_status = {c["name"]: c["value"] for c in payload["data"]["categories"]}
    assert by_status == {"done": 1, "in_progress": 1, "needs_triage": 1}

    widget_by_type = await _add_widget(
        service, dash, seed_user.id, "chart_bar", config=json.dumps({"group_by": "type"})
    )
    payload = await service.get_widget_data(dash.id, widget_by_type.id, seed_user.id)
    by_type = {c["name"]: c["value"] for c in payload["data"]["categories"]}
    assert by_type == {"bug": 2, "task": 1}


@pytest.mark.asyncio
async def test_widget_data_chart_pie_groupings(
    service, db_session, seed_user, seed_project
):
    await _seed_work_items(db_session, seed_project.id)
    dash = await _make_dashboard(service, seed_user.id, project_id=seed_project.id)

    widget = await _add_widget(service, dash, seed_user.id, "chart_pie")
    payload = await service.get_widget_data(dash.id, widget.id, seed_user.id)
    by_status = {s["label"]: s["value"] for s in payload["data"]["slices"]}
    assert by_status == {"done": 1, "in_progress": 1, "needs_triage": 1}

    widget_by_priority = await _add_widget(
        service,
        dash,
        seed_user.id,
        "chart_pie",
        config=json.dumps({"group_by": "priority"}),
    )
    payload = await service.get_widget_data(dash.id, widget_by_priority.id, seed_user.id)
    by_priority = {s["label"]: s["value"] for s in payload["data"]["slices"]}
    assert by_priority == {"high": 2, "low": 1}


@pytest.mark.asyncio
async def test_widget_data_list_recent(service, db_session, seed_user, seed_project):
    await _seed_work_items(db_session, seed_project.id)
    dash = await _make_dashboard(service, seed_user.id, project_id=seed_project.id)
    widget = await _add_widget(
        service, dash, seed_user.id, "list_recent", config=json.dumps({"limit": 2})
    )
    payload = await service.get_widget_data(dash.id, widget.id, seed_user.id)
    items = payload["data"]["items"]
    assert len(items) == 2
    expected_keys = {"id", "title", "status", "type", "priority", "updated_at"}
    assert expected_keys <= set(items[0].keys())


@pytest.mark.asyncio
async def test_widget_data_chart_burndown(service, db_session, seed_user, seed_project):
    await _seed_work_items(db_session, seed_project.id)
    dash = await _make_dashboard(service, seed_user.id, project_id=seed_project.id)
    widget = await _add_widget(service, dash, seed_user.id, "chart_burndown")
    payload = await service.get_widget_data(dash.id, widget.id, seed_user.id)
    assert payload["data"] == {
        "total_items": 3,
        "completed_items": 1,
        "remaining_items": 2,
        "completion_percentage": 33.3,
    }


@pytest.mark.asyncio
async def test_widget_data_chart_burndown_empty(
    service, db_session, seed_user, seed_project
):
    dash = await _make_dashboard(service, seed_user.id, project_id=seed_project.id)
    widget = await _add_widget(service, dash, seed_user.id, "chart_burndown")
    payload = await service.get_widget_data(dash.id, widget.id, seed_user.id)
    assert payload["data"] == {
        "total_items": 0,
        "completed_items": 0,
        "remaining_items": 0,
        "completion_percentage": 0,
    }


@pytest.mark.asyncio
async def test_widget_data_custom_query_items_by_priority(
    service, db_session, seed_user, seed_project
):
    await _seed_work_items(db_session, seed_project.id)
    dash = await _make_dashboard(service, seed_user.id, project_id=seed_project.id)
    widget = await _add_widget(
        service,
        dash,
        seed_user.id,
        "custom_query",
        config=json.dumps({"template": "items_by_priority"}),
    )
    payload = await service.get_widget_data(dash.id, widget.id, seed_user.id)
    results = {r["priority"]: r["count"] for r in payload["data"]["results"]}
    assert results == {"high": 2, "low": 1}


@pytest.mark.asyncio
async def test_widget_data_custom_query_unknown_template(
    service, db_session, seed_user, seed_project
):
    dash = await _make_dashboard(service, seed_user.id, project_id=seed_project.id)
    widget = await _add_widget(
        service, dash, seed_user.id, "custom_query", config=json.dumps({"template": "nope"})
    )
    payload = await service.get_widget_data(dash.id, widget.id, seed_user.id)
    assert payload["data"] == {"error": "Unknown template: nope"}


@pytest.mark.asyncio
async def test_widget_data_unknown_type_uses_config_data(
    service, db_session, seed_user, seed_project
):
    dash = await _make_dashboard(service, seed_user.id, project_id=seed_project.id)
    widget = DashboardWidget(
        dashboard_id=dash.id,
        widget_type="freeform",
        title="Custom",
        config=json.dumps({"data": {"note": "static"}}),
    )
    db_session.add(widget)
    await db_session.flush()
    payload = await service.get_widget_data(dash.id, widget.id, seed_user.id)
    assert payload["data"] == {"note": "static"}


@pytest.mark.asyncio
async def test_widget_data_query_error_is_reported(
    service, db_session, seed_user, seed_project
):
    dash = await _make_dashboard(service, seed_user.id, project_id=seed_project.id)
    # timedelta(days="not-a-number") raises inside the chart_line branch.
    widget = await _add_widget(
        service, dash, seed_user.id, "chart_line", config=json.dumps({"days": "bad"})
    )
    payload = await service.get_widget_data(dash.id, widget.id, seed_user.id)
    assert payload["data"]["error"].startswith("Failed to fetch widget data")
