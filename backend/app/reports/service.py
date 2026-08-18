"""Report export service: PDF and Excel generation."""

import csv
import importlib
import io
from datetime import UTC, datetime
from typing import BinaryIO, Callable, Protocol, cast

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql.elements import ColumnElement

from app.core.observability.logging import get_logger
from app.reports.schemas import ReportExportRequest

logger = get_logger("app.reports.service")


class _PdfDocument(Protocol):
    def write_pdf(self) -> bytes: ...


class _PdfFactory(Protocol):
    def __call__(self, *, string: str) -> _PdfDocument: ...


class _Worksheet(Protocol):
    title: str

    def append(self, values: list[str | int]) -> None: ...


class _Workbook(Protocol):
    @property
    def active(self) -> _Worksheet | None: ...

    def save(self, stream: BinaryIO) -> None: ...


def _load_pdf_factory() -> _PdfFactory | None:
    """Load the optional PDF renderer without making it a hard dependency."""

    try:
        module = importlib.import_module("weasyprint")
    except (ImportError, OSError):
        return None
    factory = getattr(module, "HTML", None)
    return cast(_PdfFactory, factory) if callable(factory) else None


def _load_workbook_factory() -> Callable[[], _Workbook] | None:
    """Load the optional workbook factory without making it a hard dependency."""

    try:
        module = importlib.import_module("openpyxl")
    except ImportError:
        return None
    factory = getattr(module, "Workbook", None)
    return cast(Callable[[], _Workbook], factory) if callable(factory) else None


def _report_filters(req: ReportExportRequest) -> list[ColumnElement[bool]]:
    """Base WHERE clauses shared by every report type."""
    from sqlalchemy import exists, select
    from app.models.sprint import SprintItem
    from app.models.work_item import WorkItem

    filters: list[ColumnElement[bool]] = []
    if req.project_id:
        filters.append(WorkItem.project_id == req.project_id)
    if req.sprint_id:
        filters.append(
            exists(
                select(SprintItem.id).where(
                    SprintItem.sprint_id == req.sprint_id,
                    SprintItem.work_item_id == WorkItem.id,
                )
            )
        )
    for column, key in (
        (WorkItem.status, "status"),
        (WorkItem.type, "type"),
        (WorkItem.priority, "priority"),
    ):
        if req.filters and key in req.filters:
            filters.append(column.in_(req.filters[key]))
    return filters


async def _group_count_rows(
    db: AsyncSession,
    column: InstrumentedAttribute[str],
    label_prefix: str,
    filters: list[ColumnElement[bool]],
) -> list[dict[str, str | int]]:
    """Rows counting work items grouped by ``column``."""
    from sqlalchemy import and_, func, select
    from app.models.work_item import WorkItem

    query = select(
        column,
        func.count(WorkItem.id).label("count"),
    ).group_by(column)
    if filters:
        query = query.where(and_(*filters))
    counts = (await db.execute(query)).all()
    return [
        {"field": f"{label_prefix}_{value}", "value": count}
        for value, count in counts
    ]


async def _completion_rows(
    db: AsyncSession,
    filters: list[ColumnElement[bool]],
    rate_field: str,
) -> list[dict[str, str | int]]:
    """Total/completed/remaining rows plus a percentage field."""
    from sqlalchemy import and_, func, select
    from app.models.work_item import WorkItem

    base = select(func.count(WorkItem.id))
    total_query = base if not filters else base.where(and_(*filters))
    done_query = select(func.count(WorkItem.id)).where(
        WorkItem.status.in_(["done", "closed"])
    )
    if filters:
        done_query = done_query.where(and_(*filters))

    total = (await db.execute(total_query)).scalar() or 0
    done = (await db.execute(done_query)).scalar() or 0
    return [
        {"field": "total_items", "value": total},
        {"field": "completed_items", "value": done},
        {"field": "remaining_items", "value": total - done},
        {"field": rate_field, "value": f"{(done / total * 100):.1f}%" if total > 0 else "0%"},
    ]


async def _sprint_rows(db: AsyncSession, req: ReportExportRequest) -> list[dict[str, str | int]]:
    """Sprint name/status rows when a sprint is requested."""
    from sqlalchemy import select
    from app.models.sprint import Sprint

    if not req.sprint_id:
        return []
    sprint = (
        await db.execute(select(Sprint).where(Sprint.id == req.sprint_id))
    ).scalar_one_or_none()
    if sprint is None:
        return []
    return [
        {"field": "sprint_name", "value": sprint.name},
        {"field": "sprint_status", "value": sprint.status},
    ]


async def _build_report_data(
    req: ReportExportRequest, db: AsyncSession
) -> list[dict[str, str | int]]:
    """Build report data by querying the database based on report_type.

    Fetches real data from work items, sprints, and other entities based on
    the report type and filters provided.
    """
    from app.models.work_item import WorkItem

    now = datetime.now(UTC).isoformat()
    filters = _report_filters(req)

    rows: list[dict[str, str | int]] = [
        {"field": "report_type", "value": req.report_type},
        {"field": "title", "value": req.title},
        {"field": "project_id", "value": str(req.project_id or "")},
        {"field": "sprint_id", "value": str(req.sprint_id or "")},
        {"field": "generated_at", "value": now},
    ]

    try:
        if req.report_type == "work_item_summary":
            rows.extend(await _group_count_rows(db, WorkItem.status, "status", filters))
        elif req.report_type == "work_item_by_type":
            rows.extend(await _group_count_rows(db, WorkItem.type, "type", filters))
        elif req.report_type == "work_item_by_priority":
            rows.extend(await _group_count_rows(db, WorkItem.priority, "priority", filters))
        elif req.report_type == "work_item_completion":
            rows.extend(await _completion_rows(db, filters, "completion_rate"))
        elif req.report_type == "sprint_progress":
            rows.extend(await _sprint_rows(db, req))
            rows.extend(await _completion_rows(db, filters, "progress"))
        else:
            # Default: just return metadata
            logger.warning(f"Unknown report_type: {req.report_type}, returning metadata only")

    except Exception as e:
        logger.error(f"Error fetching report data: {e}", exc_info=True)
        rows.append({"field": "error", "value": str(e)})

    return rows


class ReportService:
    """Generate PDF and Excel reports."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def generate_pdf(self, req: ReportExportRequest) -> bytes:
        """Generate a PDF report. Falls back to HTML if weasyprint is unavailable."""
        rows = await _build_report_data(req, self.db)
        now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M")

        html = f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>{req.title}</title>
<style>
body {{ font-family: Arial, sans-serif; margin: 40px; }}
h1 {{ color: #333; border-bottom: 2px solid #007bff; padding-bottom: 8px; }}
table {{ border-collapse: collapse; width: 100%; margin-top: 20px; }}
th, td {{ border: 1px solid #ddd; padding: 8px 12px; text-align: left; }}
th {{ background-color: #007bff; color: white; }}
tr:nth-child(even) {{ background-color: #f9f9f9; }}
.footer {{ margin-top: 30px; color: #999; font-size: 12px; }}
</style>
</head>
<body>
<h1>{req.title}</h1>
<p>Report type: {req.report_type}</p>
<p>Generated at: {now}</p>
<table>
<thead><tr><th>Field</th><th>Value</th></tr></thead>
<tbody>
"""
        for row in rows:
            html += f"<tr><td>{row['field']}</td><td>{row['value']}</td></tr>\n"

        html += """</tbody></table>
<div class="footer">RDTools Report Export</div>
</body></html>"""

        # Try the optional renderer, fall back to raw HTML bytes.
        pdf_factory = _load_pdf_factory()
        if pdf_factory is not None:
            pdf_bytes = pdf_factory(string=html).write_pdf()
            logger.info("Generated PDF report: %s (%d bytes)", req.title, len(pdf_bytes))
            return pdf_bytes
        logger.warning("weasyprint unavailable, falling back to HTML for report: %s", req.title)
        return html.encode("utf-8")

    async def generate_excel(self, req: ReportExportRequest) -> bytes:
        """Generate an Excel/CSV report. Falls back to CSV if openpyxl is unavailable."""
        rows = await _build_report_data(req, self.db)
        workbook_factory = _load_workbook_factory()
        if workbook_factory is not None:
            wb = workbook_factory()
            ws = wb.active
            if ws is None:
                raise RuntimeError("openpyxl did not provide an active worksheet")
            ws.title = req.title[:31]  # Excel sheet name limit
            ws.append(["Field", "Value"])
            for row in rows:
                ws.append([row["field"], row["value"]])

            buf = io.BytesIO()
            wb.save(buf)
            logger.info("Generated Excel report: %s (%d bytes)", req.title, len(buf.getvalue()))
            return buf.getvalue()

        logger.warning("openpyxl unavailable, falling back to CSV for report: %s", req.title)
        # Fallback to CSV
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=["field", "value"])
        writer.writeheader()
        writer.writerows(rows)
        return buf.getvalue().encode("utf-8")
