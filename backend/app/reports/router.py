"""Reports export router: PDF and Excel generation."""

from datetime import date
import uuid

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.reports.management import (
    build_project_management_report,
    project_management_report_csv,
)
from app.reports.management_schemas import ProjectManagementReport
from app.reports.schemas import ReportExportRequest
from app.reports.service import ReportService

router = APIRouter(prefix="/reports", tags=["报告导出"])


async def _project_management_report(
    project_id: uuid.UUID,
    date_from: date,
    date_to: date,
    as_of: date | None,
    db: AsyncSession,
    current_user: User,
) -> ProjectManagementReport:
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    return await build_project_management_report(
        db,
        project_id=project_id,
        user=current_user,
        date_from=date_from,
        date_to=date_to,
        as_of=as_of or date.today(),
    )


@router.get("/projects/{project_id}/management", response_model=ProjectManagementReport)
async def get_project_management_report(
    project_id: uuid.UUID,
    date_from: date,
    date_to: date,
    as_of: date | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return permission-scoped work-hour, people, risk and defect reports."""
    return await _project_management_report(
        project_id, date_from, date_to, as_of, db, current_user
    )


@router.get("/projects/{project_id}/management.csv")
async def export_project_management_report_csv(
    project_id: uuid.UUID,
    date_from: date,
    date_to: date,
    as_of: date | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Export the same aggregate response as CSV, under the same permission scope."""
    report = await _project_management_report(
        project_id, date_from, date_to, as_of, db, current_user
    )
    return Response(
        content="\ufeff" + project_management_report_csv(report),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": "attachment; filename=project-management-report.csv"
        },
    )


async def _check_report_permission(
    db: AsyncSession, user: User, req: ReportExportRequest
) -> None:
    if req.project_id:
        await ensure_project_permission(
            db, user, req.project_id, PermissionResource.projects, PermissionAction.view
        )

@router.post("/export/pdf")
async def export_pdf(
    req: ReportExportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Export a report as PDF (or HTML fallback)."""
    await _check_report_permission(db, current_user, req)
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
    await _check_report_permission(db, current_user, req)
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
