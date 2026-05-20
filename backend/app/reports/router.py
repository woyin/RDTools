"""Reports export router: PDF and Excel generation."""

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.reports.schemas import ReportExportRequest
from app.reports.service import ReportService

router = APIRouter(prefix="/reports", tags=["报告导出"])


@router.post("/export/pdf")
async def export_pdf(
    req: ReportExportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Export a report as PDF (or HTML fallback)."""
    svc = ReportService(db)
    data = await svc.generate_pdf(req)

    # Check if it's actual PDF (starts with %PDF) or HTML fallback
    content_type = "application/pdf" if data[:4] == b"%PDF" else "text/html"
    filename = req.title.replace(" ", "_") + ("_report.pdf" if content_type == "application/pdf" else "_report.html")

    return Response(
        content=data,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/export/excel")
async def export_excel(
    req: ReportExportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Export a report as Excel (or CSV fallback)."""
    svc = ReportService(db)
    data = await svc.generate_excel(req)

    # Check if xlsx (starts with PK zip header) or CSV
    content_type = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if data[:2] == b"PK"
        else "text/csv"
    )
    ext = "xlsx" if content_type.startswith("application") else "csv"
    filename = req.title.replace(" ", "_") + f"_report.{ext}"

    return Response(
        content=data,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
