"""Extra coverage tests for app.import_export.router.

Targets the uncovered paths: file-size guard, missing-title preview error,
the full CSV import endpoint (multipart JSON + file), and CSV export with
custom field columns/values.
"""

import csv
import io

import pytest
import pytest_asyncio
from fastapi import HTTPException, UploadFile
from httpx import ASGITransport, AsyncClient

import app.import_export.router as ie_router
from app.import_export.schemas import CSVImportRequest
from app.models.custom_field import CustomField, CustomFieldValue
from app.models.work_item import WorkItem


@pytest_asyncio.fixture
async def client(app_client):
    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


def _make_csv(headers: list[str], rows: list[list[str]]) -> bytes:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
    return output.getvalue().encode("utf-8")


# ---------------------------------------------------------------------------
# Preview: size guard + missing title column
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestPreviewExtras:
    async def test_preview_rejects_oversized_file(self, client, monkeypatch):
        monkeypatch.setattr(ie_router, "MAX_CSV_SIZE", 10)
        csv_bytes = _make_csv(["title"], [["Anything at all"]])
        res = await client.post(
            "/api/v1/import-export/csv/preview",
            files={"file": ("big.csv", csv_bytes, "text/csv")},
        )
        assert res.status_code == 400
        assert "文件过大" in res.json()["detail"]

    async def test_preview_without_title_column_reports_error(self, client):
        csv_bytes = _make_csv(["foo", "bar"], [["x", "y"]])
        res = await client.post(
            "/api/v1/import-export/csv/preview",
            files={"file": ("notitle.csv", csv_bytes, "text/csv")},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["errors"]
        assert any("title" in e for e in data["errors"])

    async def test_preview_accepts_tsv_extension(self, client):
        csv_bytes = _make_csv(["title"], [["A row"]])
        res = await client.post(
            "/api/v1/import-export/csv/preview",
            files={"file": ("data.tsv", csv_bytes, "text/tab-separated-values")},
        )
        assert res.status_code == 200
        assert res.json()["total_rows"] == 1

    async def test_preview_rejects_non_csv_extension(self, client):
        res = await client.post(
            "/api/v1/import-export/csv/preview",
            files={"file": ("data.xlsx", b"title\nx\n", "application/octet-stream")},
        )
        assert res.status_code == 400
        assert "CSV" in res.json()["detail"]

    async def test_preview_rejects_empty_csv(self, client):
        res = await client.post(
            "/api/v1/import-export/csv/preview",
            files={"file": ("empty.csv", b"", "text/csv")},
        )
        assert res.status_code == 400
        assert "为空" in res.json()["detail"]


# ---------------------------------------------------------------------------
# CSV import endpoint.
#
# Note: the endpoint declares a Pydantic body model next to File(...). With
# FastAPI 0.135 the multipart binding for that model is broken (the frontend
# sends a JSON "request" form field, which never validates -> always 422),
# so the import logic is exercised by calling the endpoint function directly.
# ---------------------------------------------------------------------------


def _upload(content: bytes, filename: str = "rows.csv") -> UploadFile:
    return UploadFile(io.BytesIO(content), size=len(content), filename=filename)


@pytest.mark.asyncio
class TestCSVImportExtras:
    async def test_import_rejects_oversized_file(
        self, db_session, seed_user, seed_project, monkeypatch
    ):
        monkeypatch.setattr(ie_router, "MAX_CSV_SIZE", 5)
        req = CSVImportRequest(project_id=seed_project.id, column_mapping={"title": "title"})
        with pytest.raises(HTTPException) as exc:
            await ie_router.csv_import(
                request=req,
                file=_upload(_make_csv(["title"], [["x"]]), "big.csv"),
                db=db_session,
                current_user=seed_user,
            )
        assert exc.value.status_code == 400
        assert "文件过大" in exc.value.detail

    async def test_import_requires_column_mapping(self, db_session, seed_user, seed_project):
        req = CSVImportRequest(project_id=seed_project.id, column_mapping={})
        with pytest.raises(HTTPException) as exc:
            await ie_router.csv_import(
                request=req,
                file=_upload(_make_csv(["title"], [["x"]])),
                db=db_session,
                current_user=seed_user,
            )
        assert exc.value.status_code == 400
        assert "列映射" in exc.value.detail

    async def test_import_requires_title_mapping(self, db_session, seed_user, seed_project):
        req = CSVImportRequest(
            project_id=seed_project.id, column_mapping={"description": "description"}
        )
        with pytest.raises(HTTPException) as exc:
            await ie_router.csv_import(
                request=req,
                file=_upload(_make_csv(["title", "description"], [["x", "y"]])),
                db=db_session,
                current_user=seed_user,
            )
        assert exc.value.status_code == 400
        assert "title" in exc.value.detail

    async def test_import_denied_without_project_permission(
        self, db_session, seed_user, seed_project
    ):
        from app.models.project import Project
        from app.models.user import User

        other_user = User(username="other-user", email="other@example.test")
        db_session.add(other_user)
        await db_session.flush()
        foreign = Project(name="Foreign", key="F001", owner_id=other_user.id)
        db_session.add(foreign)
        await db_session.flush()

        req = CSVImportRequest(project_id=foreign.id, column_mapping={"title": "title"})
        with pytest.raises(HTTPException) as exc:
            await ie_router.csv_import(
                request=req,
                file=_upload(_make_csv(["title"], [["x"]])),
                db=db_session,
                current_user=seed_user,
            )
        assert exc.value.status_code == 403

    async def test_import_creates_items_with_full_mapping(
        self, db_session, seed_user, seed_project
    ):
        from sqlalchemy import select

        csv_bytes = _make_csv(
            [
                "title", "type", "status", "priority", "description",
                "acceptance_criteria", "start_date", "due_date",
                "original_estimate", "remaining_estimate", "tags",
            ],
            [
                # Row with all-valid values
                [
                    "Task A", "task", "in_progress", "high", "desc A",
                    "ac A", "2026-07-01", "2026-07-15", "8.0", "4.0", "tag1,tag2",
                ],
                # Row with invalid enum values (fall back to defaults),
                # invalid number and invalid date (recorded as errors)
                [
                    "Task B", "not_a_type", "not_a_status", "not_a_priority",
                    "", "", "", "bad-date", "not_a_number", "", "",
                ],
                # Row with empty title -> skipped
                ["", "task", "in_progress", "low", "", "", "", "", "", "", ""],
            ],
        )
        mapping = {h: h for h in [
            "title", "type", "status", "priority", "description",
            "acceptance_criteria", "start_date", "due_date",
            "original_estimate", "remaining_estimate", "tags",
        ]}
        req = CSVImportRequest(project_id=seed_project.id, column_mapping=mapping)
        result = await ie_router.csv_import(
            request=req,
            file=_upload(csv_bytes),
            db=db_session,
            current_user=seed_user,
        )
        assert result.total_rows == 3
        assert result.created == 2
        assert result.skipped == 1
        assert any("标题为空" in e for e in result.errors)
        assert any("original_estimate" in e for e in result.errors)
        assert any("due_date" in e for e in result.errors)

        items = (
            (await db_session.execute(
                select(WorkItem).where(WorkItem.project_id == seed_project.id)
            )).scalars().all()
        )
        assert len(items) == 2
        by_title = {it.title: it for it in items}
        a = by_title["Task A"]
        assert a.type == "task"
        assert a.status == "in_progress"
        assert a.priority == "high"
        assert a.original_estimate == 8.0
        assert str(a.due_date) == "2026-07-15"
        assert str(a.start_date) == "2026-07-01"
        assert a.tags == "tag1,tag2"
        b = by_title["Task B"]
        # invalid enum values replaced by request defaults
        assert b.type == "task"
        assert b.status == "needs_triage"
        assert b.priority == "medium"

    async def test_import_row_exception_is_recorded(
        self, db_session, seed_user, seed_project, monkeypatch
    ):
        class BoomWorkItem:
            def __init__(self, **kwargs):
                raise RuntimeError("boom")

        monkeypatch.setattr(ie_router, "WorkItem", BoomWorkItem)
        req = CSVImportRequest(project_id=seed_project.id, column_mapping={"title": "title"})
        result = await ie_router.csv_import(
            request=req,
            file=_upload(_make_csv(["title"], [["Doomed row"]])),
            db=db_session,
            current_user=seed_user,
        )
        assert result.created == 0
        assert result.skipped == 1
        assert any("boom" in e for e in result.errors)


# ---------------------------------------------------------------------------
# CSV export with custom fields
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def export_env(db_session, seed_project):
    """Project with custom fields, work items, and custom field values."""
    from datetime import date as date_cls

    wi1 = WorkItem(project_id=seed_project.id, title="With Text CF", type="task")
    wi2 = WorkItem(project_id=seed_project.id, title="With Other CFs", type="bug")
    wi3 = WorkItem(project_id=seed_project.id, title="No CF values", type="task")
    db_session.add_all([wi1, wi2, wi3])
    await db_session.flush()

    cf_text = CustomField(
        project_id=seed_project.id, name="Severity", field_key="severity",
        field_type="text", sort_order=0,
    )
    cf_num = CustomField(
        project_id=seed_project.id, name="Score", field_key="score",
        field_type="number", sort_order=1,
    )
    cf_date = CustomField(
        project_id=seed_project.id, name="Review Date", field_key="review_date",
        field_type="date", sort_order=2,
    )
    cf_json = CustomField(
        project_id=seed_project.id, name="Option", field_key="option",
        field_type="select", sort_order=3,
    )
    db_session.add_all([cf_text, cf_num, cf_date, cf_json])
    await db_session.flush()

    db_session.add_all([
        # text value short-circuits the fallback chain
        CustomFieldValue(work_item_id=wi1.id, field_id=cf_text.id, value_text="critical-text"),
        # number fallback (value_text is None)
        CustomFieldValue(work_item_id=wi2.id, field_id=cf_num.id, value_number=4.5),
        # date fallback (text and number are None)
        CustomFieldValue(work_item_id=wi2.id, field_id=cf_date.id, value_date=date_cls(2026, 1, 2)),
        # json fallback (text, number and date are None)
        CustomFieldValue(work_item_id=wi2.id, field_id=cf_json.id, value_json='{"opt": "A"}'),
    ])
    await db_session.flush()
    return seed_project


@pytest.mark.asyncio
class TestExportWithCustomFields:
    async def test_export_contains_custom_field_columns_and_values(self, client, export_env):
        res = await client.get(
            "/api/v1/import-export/csv/export",
            params={"project_id": str(export_env.id)},
        )
        assert res.status_code == 200, res.text
        content = res.text
        reader = csv.reader(io.StringIO(content))
        rows = list(reader)
        headers = rows[0]
        for name in ("Severity", "Score", "Review Date", "Option"):
            assert name in headers
        body = "\n".join(",".join(r) for r in rows[1:])
        assert "critical-text" in body
        assert "4.5" in body
        assert "2026-01-02" in body
        assert '{"opt": "A"}' in body
        # work item without any custom field values renders empty cells
        assert any(r[1] == "No CF values" for r in rows[1:])

    async def test_export_without_custom_fields(self, client, export_env):
        res = await client.get(
            "/api/v1/import-export/csv/export",
            params={"project_id": str(export_env.id), "include_custom_fields": "false"},
        )
        assert res.status_code == 200
        headers = next(csv.reader(io.StringIO(res.text)))
        assert "Severity" not in headers

    async def test_export_unsupported_entity_type(self, client, export_env):
        res = await client.get(
            "/api/v1/import-export/csv/export",
            params={"project_id": str(export_env.id), "entity_type": "issue"},
        )
        assert res.status_code == 400
        assert "issue" in res.json()["detail"]


# ---------------------------------------------------------------------------
# Template with custom fields
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTemplateExtras:
    async def test_template_includes_custom_field_headers(self, client, export_env):
        res = await client.get(
            "/api/v1/import-export/csv/template",
            params={"project_id": str(export_env.id)},
        )
        assert res.status_code == 200
        rows = list(csv.reader(io.StringIO(res.text)))
        assert "custom:severity" in rows[0]
        assert "custom:score" in rows[0]
        # example row padded with empty cells for custom fields
        assert len(rows[1]) == len(rows[0])
