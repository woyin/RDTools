"""Report export service: PDF and Excel generation."""

import csv
import io
import json
from datetime import UTC, datetime
import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.reports.schemas import ReportExportRequest


def _build_report_data(req: ReportExportRequest) -> list[dict]:
    """Build a simple data structure from the request for export.

    This is a placeholder that generates sample data based on report_type.
    In production, this would call the appropriate service methods.
    """
    now = datetime.now(UTC).isoformat()
    rows = [
        {"field": "report_type", "value": req.report_type},
        {"field": "title", "value": req.title},
        {"field": "project_id", "value": str(req.project_id or "")},
        {"field": "sprint_id", "value": str(req.sprint_id or "")},
        {"field": "generated_at", "value": now},
    ]
    if req.filters:
        rows.append({"field": "filters", "value": json.dumps(req.filters)})
    return rows


class ReportService:
    """Generate PDF and Excel reports."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def generate_pdf(self, req: ReportExportRequest) -> bytes:
        """Generate a PDF report. Falls back to HTML if weasyprint is unavailable."""
        rows = _build_report_data(req)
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
            return pdf_bytes
        except ImportError:
            # Return HTML as bytes with a note in the content
            return html.encode("utf-8")

    async def generate_excel(self, req: ReportExportRequest) -> bytes:
        """Generate an Excel/CSV report. Falls back to CSV if openpyxl is unavailable."""
        rows = _build_report_data(req)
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
            return buf.getvalue()

        except ImportError:
            # Fallback to CSV
            buf = io.StringIO()
            writer = csv.DictWriter(buf, fieldnames=["field", "value"])
            writer.writeheader()
            writer.writerows(rows)
            return buf.getvalue().encode("utf-8")
