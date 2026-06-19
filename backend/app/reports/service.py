"""Report export service: PDF and Excel generation."""

import csv
import io
import json
import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.reports.schemas import ReportExportRequest
from app.core.observability.logging import get_logger

logger = get_logger("app.reports.service")


async def _build_report_data(req: ReportExportRequest, db: AsyncSession) -> list[dict]:
    """Build report data by querying the database based on report_type.
    
    Fetches real data from work items, sprints, and other entities based on
    the report type and filters provided.
    """
    from sqlalchemy import select, func, and_
    from app.models.work_item import WorkItem
    from app.models.sprint import Sprint
    
    now = datetime.now(UTC).isoformat()
    
    # Build base filters
    filters = []
    if req.project_id:
        filters.append(WorkItem.project_id == req.project_id)
    if req.sprint_id:
        filters.append(WorkItem.sprint_id == req.sprint_id)
    if req.filters:
        # Apply additional filters from request
        if "status" in req.filters:
            filters.append(WorkItem.status.in_(req.filters["status"]))
        if "type" in req.filters:
            filters.append(WorkItem.type.in_(req.filters["type"]))
        if "priority" in req.filters:
            filters.append(WorkItem.priority.in_(req.filters["priority"]))
    
    rows = [
        {"field": "report_type", "value": req.report_type},
        {"field": "title", "value": req.title},
        {"field": "project_id", "value": str(req.project_id or "")},
        {"field": "sprint_id", "value": str(req.sprint_id or "")},
        {"field": "generated_at", "value": now},
    ]
    
    try:
        if req.report_type == "work_item_summary":
            # Count work items by status
            query = select(
                WorkItem.status,
                func.count(WorkItem.id).label("count")
            ).group_by(WorkItem.status)
            if filters:
                query = query.where(and_(*filters))
            
            result = await db.execute(query)
            status_counts = result.all()
            
            for status, count in status_counts:
                rows.append({"field": f"status_{status}", "value": count})
        
        elif req.report_type == "work_item_by_type":
            # Count work items by type
            query = select(
                WorkItem.type,
                func.count(WorkItem.id).label("count")
            ).group_by(WorkItem.type)
            if filters:
                query = query.where(and_(*filters))
            
            result = await db.execute(query)
            type_counts = result.all()
            
            for item_type, count in type_counts:
                rows.append({"field": f"type_{item_type}", "value": count})
        
        elif req.report_type == "work_item_by_priority":
            # Count work items by priority
            query = select(
                WorkItem.priority,
                func.count(WorkItem.id).label("count")
            ).group_by(WorkItem.priority)
            if filters:
                query = query.where(and_(*filters))
            
            result = await db.execute(query)
            priority_counts = result.all()
            
            for priority, count in priority_counts:
                rows.append({"field": f"priority_{priority}", "value": count})
        
        elif req.report_type == "work_item_completion":
            # Calculate completion metrics
            total_query = select(func.count(WorkItem.id))
            done_query = select(func.count(WorkItem.id)).where(
                WorkItem.status.in_(["done", "closed"])
            )
            
            if filters:
                total_query = total_query.where(and_(*filters))
                done_query = done_query.where(and_(*filters))
            
            total = (await db.execute(total_query)).scalar() or 0
            done = (await db.execute(done_query)).scalar() or 0
            
            rows.extend([
                {"field": "total_items", "value": total},
                {"field": "completed_items", "value": done},
                {"field": "remaining_items", "value": total - done},
                {"field": "completion_rate", "value": f"{(done/total*100):.1f}%" if total > 0 else "0%"},
            ])
        
        elif req.report_type == "sprint_progress":
            # Sprint progress metrics
            if req.sprint_id:
                sprint_query = select(Sprint).where(Sprint.id == req.sprint_id)
                sprint_result = await db.execute(sprint_query)
                sprint = sprint_result.scalar_one_or_none()
                
                if sprint:
                    rows.append({"field": "sprint_name", "value": sprint.name})
                    rows.append({"field": "sprint_status", "value": sprint.status})
            
            # Count items in sprint
            total_query = select(func.count(WorkItem.id))
            done_query = select(func.count(WorkItem.id)).where(
                WorkItem.status.in_(["done", "closed"])
            )
            
            if filters:
                total_query = total_query.where(and_(*filters))
                done_query = done_query.where(and_(*filters))
            
            total = (await db.execute(total_query)).scalar() or 0
            done = (await db.execute(done_query)).scalar() or 0
            
            rows.extend([
                {"field": "total_items", "value": total},
                {"field": "completed_items", "value": done},
                {"field": "progress", "value": f"{(done/total*100):.1f}%" if total > 0 else "0%"},
            ])
        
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

        # Try weasyprint, fall back to raw HTML bytes
        try:
            from weasyprint import HTML as WeasyHTML

            pdf_bytes = WeasyHTML(string=html).write_pdf()
            logger.info("Generated PDF report: %s (%d bytes)", req.title, len(pdf_bytes))
            return pdf_bytes
        except ImportError:
            logger.warning("weasyprint unavailable, falling back to HTML for report: %s", req.title)
            return html.encode("utf-8")

    async def generate_excel(self, req: ReportExportRequest) -> bytes:
        """Generate an Excel/CSV report. Falls back to CSV if openpyxl is unavailable."""
        rows = await _build_report_data(req, self.db)
        now = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")

        try:
            import openpyxl

            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = req.title[:31]  # Excel sheet name limit
            ws.append(["Field", "Value"])
            for row in rows:
                ws.append([row["field"], row["value"]])

            buf = io.BytesIO()
            wb.save(buf)
            logger.info("Generated Excel report: %s (%d bytes)", req.title, len(buf.getvalue()))
            return buf.getvalue()

        except ImportError:
            logger.warning("openpyxl unavailable, falling back to CSV for report: %s", req.title)
            # Fallback to CSV
            buf = io.StringIO()
            writer = csv.DictWriter(buf, fieldnames=["field", "value"])
            writer.writeheader()
            writer.writerows(rows)
            return buf.getvalue().encode("utf-8")
