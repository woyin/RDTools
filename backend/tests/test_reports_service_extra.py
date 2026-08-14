"""Extra unit tests for app.reports.service: data building and PDF/Excel generation."""

import sys
import types
import uuid

import pytest

from app.models.sprint import Sprint, SprintItem
from app.models.work_item import WorkItem
from app.reports.schemas import ReportExportRequest
from app.reports.service import (
    ReportService,
    _build_report_data,
    _load_pdf_factory,
    _load_workbook_factory,
)


class _BrokenSession:
    """Stub session whose execute always raises."""

    async def execute(self, *args, **kwargs):
        raise RuntimeError("db exploded")


class _FakeWorksheet:
    def __init__(self):
        self.title = ""
        self.rows: list[list[str | int]] = []

    def append(self, values):
        self.rows.append(list(values))


class _FakeWorkbook:
    def __init__(self):
        self._ws = _FakeWorksheet()

    @property
    def active(self):
        return self._ws

    def save(self, stream):
        stream.write(b"XLSX-FAKE")


class _NoSheetWorkbook:
    @property
    def active(self):
        return None

    def save(self, stream):  # pragma: no cover - never reached in tests
        raise AssertionError("save should not be called")


async def _seed_work_items(db, project_id):
    items = [
        WorkItem(project_id=project_id, title="Done bug", status="done", type="bug", priority="high"),
        WorkItem(project_id=project_id, title="Active task", status="in_progress", type="task", priority="low"),
        WorkItem(project_id=project_id, title="Closed bug", status="closed", type="bug", priority="medium"),
    ]
    for item in items:
        db.add(item)
    await db.flush()
    return items


def _as_dict(rows):
    return {row["field"]: row["value"] for row in rows}


def _install_fake_weasyprint(monkeypatch, html_attr):
    module = types.ModuleType("weasyprint")
    module.HTML = html_attr
    monkeypatch.setitem(sys.modules, "weasyprint", module)


def _install_fake_openpyxl(monkeypatch, workbook_attr):
    module = types.ModuleType("openpyxl")
    module.Workbook = workbook_attr
    monkeypatch.setitem(sys.modules, "openpyxl", module)


# ---------------------------------------------------------------------------
# _build_report_data
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_build_report_data_work_item_summary_with_filters(db_session, seed_project):
    await _seed_work_items(db_session, seed_project.id)
    req = ReportExportRequest(
        report_type="work_item_summary",
        title="Summary",
        project_id=seed_project.id,
        filters={
            "status": ["done", "closed"],
            "type": ["bug"],
            "priority": ["high", "medium"],
        },
    )
    data = _as_dict(await _build_report_data(req, db_session))
    assert data["status_done"] == 1
    assert data["status_closed"] == 1
    assert "status_in_progress" not in data


@pytest.mark.asyncio
async def test_build_report_data_by_type(db_session, seed_project):
    await _seed_work_items(db_session, seed_project.id)
    req = ReportExportRequest(report_type="work_item_by_type", project_id=seed_project.id)
    data = _as_dict(await _build_report_data(req, db_session))
    assert data["type_bug"] == 2
    assert data["type_task"] == 1


@pytest.mark.asyncio
async def test_build_report_data_by_priority(db_session, seed_project):
    await _seed_work_items(db_session, seed_project.id)
    req = ReportExportRequest(report_type="work_item_by_priority", project_id=seed_project.id)
    data = _as_dict(await _build_report_data(req, db_session))
    assert data["priority_high"] == 1
    assert data["priority_low"] == 1
    assert data["priority_medium"] == 1


@pytest.mark.asyncio
async def test_build_report_data_completion(db_session, seed_project):
    await _seed_work_items(db_session, seed_project.id)
    req = ReportExportRequest(report_type="work_item_completion", project_id=seed_project.id)
    data = _as_dict(await _build_report_data(req, db_session))
    assert data["total_items"] == 3
    assert data["completed_items"] == 2
    assert data["remaining_items"] == 1
    assert data["completion_rate"] == "66.7%"


@pytest.mark.asyncio
async def test_build_report_data_completion_empty(db_session, seed_project):
    req = ReportExportRequest(report_type="work_item_completion", project_id=seed_project.id)
    data = _as_dict(await _build_report_data(req, db_session))
    assert data["total_items"] == 0
    assert data["completed_items"] == 0
    assert data["completion_rate"] == "0%"


@pytest.mark.asyncio
async def test_build_report_data_sprint_progress(db_session, seed_project):
    items = await _seed_work_items(db_session, seed_project.id)
    sprint = Sprint(project_id=seed_project.id, name="Sprint 1", status="active")
    db_session.add(sprint)
    await db_session.flush()
    db_session.add(
        SprintItem(sprint_id=sprint.id, work_item_id=items[0].id, title="Linked item")
    )
    await db_session.flush()

    req = ReportExportRequest(
        report_type="sprint_progress",
        project_id=seed_project.id,
        sprint_id=sprint.id,
    )
    data = _as_dict(await _build_report_data(req, db_session))
    assert data["sprint_name"] == "Sprint 1"
    assert data["sprint_status"] == "active"
    # The sprint_id exists() filter restricts counts to sprint-linked items.
    assert data["total_items"] == 1
    assert data["completed_items"] == 1
    assert data["progress"] == "100.0%"


@pytest.mark.asyncio
async def test_build_report_data_sprint_progress_missing_sprint(db_session, seed_project):
    await _seed_work_items(db_session, seed_project.id)
    req = ReportExportRequest(
        report_type="sprint_progress",
        project_id=seed_project.id,
        sprint_id=uuid.uuid4(),
    )
    data = _as_dict(await _build_report_data(req, db_session))
    assert "sprint_name" not in data
    # No item is linked to a nonexistent sprint.
    assert data["total_items"] == 0
    assert data["progress"] == "0%"


@pytest.mark.asyncio
async def test_build_report_data_unknown_type_metadata_only(db_session):
    req = ReportExportRequest(report_type="mystery", title="M")
    rows = await _build_report_data(req, db_session)
    data = _as_dict(rows)
    assert data["report_type"] == "mystery"
    assert len(rows) == 5  # metadata rows only


@pytest.mark.asyncio
async def test_build_report_data_error_path():
    req = ReportExportRequest(report_type="work_item_summary", title="X")
    rows = await _build_report_data(req, _BrokenSession())
    data = _as_dict(rows)
    assert "error" in data
    assert "db exploded" in data["error"]


# ---------------------------------------------------------------------------
# Optional renderer/workbook loaders
# ---------------------------------------------------------------------------


def test_load_pdf_factory_import_failure(monkeypatch):
    monkeypatch.delitem(sys.modules, "weasyprint", raising=False)
    assert _load_pdf_factory() is None


def test_load_pdf_factory_callable(monkeypatch):
    class FakeHtml:
        def __init__(self, *, string):
            self.string = string

        def write_pdf(self):
            return b"%PDF-fake"

    _install_fake_weasyprint(monkeypatch, FakeHtml)
    factory = _load_pdf_factory()
    assert factory is not None
    assert factory(string="x").write_pdf() == b"%PDF-fake"


def test_load_pdf_factory_not_callable(monkeypatch):
    _install_fake_weasyprint(monkeypatch, None)
    assert _load_pdf_factory() is None


def test_load_workbook_factory_import_failure(monkeypatch):
    monkeypatch.delitem(sys.modules, "openpyxl", raising=False)
    assert _load_workbook_factory() is None


def test_load_workbook_factory_callable(monkeypatch):
    _install_fake_openpyxl(monkeypatch, _FakeWorkbook)
    factory = _load_workbook_factory()
    assert factory is not None
    assert factory().active is not None


def test_load_workbook_factory_not_callable(monkeypatch):
    _install_fake_openpyxl(monkeypatch, None)
    assert _load_workbook_factory() is None


# ---------------------------------------------------------------------------
# ReportService.generate_pdf
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_generate_pdf_with_renderer(db_session, seed_project, monkeypatch):
    class FakeHtml:
        def __init__(self, *, string):
            self.string = string

        def write_pdf(self):
            return b"%PDF-1.4 fake"

    _install_fake_weasyprint(monkeypatch, FakeHtml)
    service = ReportService(db_session)
    req = ReportExportRequest(
        report_type="work_item_summary", title="PDF Report", project_id=seed_project.id
    )
    assert await service.generate_pdf(req) == b"%PDF-1.4 fake"


@pytest.mark.asyncio
async def test_generate_pdf_html_fallback(db_session, seed_project, monkeypatch):
    monkeypatch.delitem(sys.modules, "weasyprint", raising=False)
    await _seed_work_items(db_session, seed_project.id)
    service = ReportService(db_session)
    req = ReportExportRequest(
        report_type="work_item_summary", title="Fallback", project_id=seed_project.id
    )
    out = await service.generate_pdf(req)
    assert out.startswith(b"<!DOCTYPE html>")
    assert b"Fallback" in out
    assert b"status_done" in out


# ---------------------------------------------------------------------------
# ReportService.generate_excel
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_generate_excel_with_workbook_factory(db_session, seed_project, monkeypatch):
    await _seed_work_items(db_session, seed_project.id)
    created: list[_FakeWorkbook] = []

    def factory():
        wb = _FakeWorkbook()
        created.append(wb)
        return wb

    _install_fake_openpyxl(monkeypatch, factory)
    service = ReportService(db_session)
    long_title = "T" * 50
    req = ReportExportRequest(
        report_type="work_item_summary", title=long_title, project_id=seed_project.id
    )
    out = await service.generate_excel(req)
    assert out == b"XLSX-FAKE"

    ws = created[0].active
    assert ws.title == "T" * 31  # truncated to Excel's sheet-name limit
    assert ws.rows[0] == ["Field", "Value"]
    fields = [row[0] for row in ws.rows]
    assert "status_done" in fields


@pytest.mark.asyncio
async def test_generate_excel_no_active_worksheet(db_session, monkeypatch):
    _install_fake_openpyxl(monkeypatch, _NoSheetWorkbook)
    service = ReportService(db_session)
    req = ReportExportRequest(report_type="anything", title="X")
    with pytest.raises(RuntimeError, match="active worksheet"):
        await service.generate_excel(req)


@pytest.mark.asyncio
async def test_generate_excel_csv_fallback(db_session, seed_project, monkeypatch):
    monkeypatch.delitem(sys.modules, "openpyxl", raising=False)
    await _seed_work_items(db_session, seed_project.id)
    service = ReportService(db_session)
    req = ReportExportRequest(
        report_type="work_item_summary", title="CSV Report", project_id=seed_project.id
    )
    out = await service.generate_excel(req)
    text = out.decode("utf-8")
    assert text.startswith("field,value")
    assert "status_done" in text
