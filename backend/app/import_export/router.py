"""Import/Export router: CSV and Excel import/export for work items."""

import csv
import io
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.import_export.schemas import (
    CSVImportPreview,
    CSVImportRequest,
    CSVImportResult,
    ExportRequest,
)
from app.models.custom_field import CustomField, CustomFieldValue
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemPriority, WorkItemStatus, WorkItemType

router = APIRouter(prefix="/import-export", tags=["import-export"])

# Max CSV file size: 10 MB
MAX_CSV_SIZE = 10 * 1024 * 1024

# Valid field mappings for CSV import
VALID_FIELDS = {
    "title": str,
    "description": str,
    "type": str,
    "status": str,
    "priority": str,
    "acceptance_criteria": str,
    "due_date": str,
    "start_date": str,
    "original_estimate": float,
    "remaining_estimate": float,
    "tags": str,
}


def _parse_csv(content: bytes, encoding: str = "utf-8") -> tuple[list[str], list[dict]]:
    """Parse CSV content and return (headers, rows)."""
    text = content.decode(encoding)
    reader = csv.DictReader(io.StringIO(text))
    headers = reader.fieldnames or []
    rows = list(reader)
    return headers, rows


@router.post("/csv/preview", response_model=CSVImportPreview)
async def csv_import_preview(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Preview CSV file before import. Shows column mapping suggestions."""
    if not file.filename or not file.filename.endswith((".csv", ".tsv")):
        raise HTTPException(status_code=400, detail="仅支持 CSV/TSV 文件")

    content = await file.read()
    if len(content) > MAX_CSV_SIZE:
        raise HTTPException(status_code=400, detail=f"文件过大 (最大 {MAX_CSV_SIZE // (1024 * 1024)}MB)")
    headers, rows = _parse_csv(content)

    if not headers:
        raise HTTPException(status_code=400, detail="CSV 文件为空或格式错误")

    # Auto-suggest column mappings
    suggestions: dict[str, str] = {}
    field_keywords = {
        "title": ["title", "标题", "name", "名称", "summary"],
        "description": ["description", "描述", "desc", "detail", "详情"],
        "type": ["type", "类型", "issue_type"],
        "status": ["status", "状态"],
        "priority": ["priority", "优先级", "severity"],
        "acceptance_criteria": ["acceptance", "验收标准", "ac"],
        "due_date": ["due_date", "截止日期", "deadline", "due"],
        "start_date": ["start_date", "开始日期", "start"],
        "tags": ["tags", "标签", "labels"],
    }

    for field, keywords in field_keywords.items():
        for header in headers:
            if header.lower().strip() in [k.lower() for k in keywords]:
                suggestions[header] = field
                break

    # Preview first 5 rows
    preview_rows = rows[:5]

    # Validation errors
    errors: list[str] = []
    if not any(suggestions.get(h) == "title" for h in headers):
        errors.append("未找到标题列，请确保有一列映射到 'title'")

    return CSVImportPreview(
        filename=file.filename or "unknown.csv",
        total_rows=len(rows),
        columns=headers,
        preview_rows=preview_rows,
        errors=errors,
    )


@router.post("/csv/import", response_model=CSVImportResult)
async def csv_import(
    request: CSVImportRequest,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Import work items from CSV file."""
    await ensure_project_permission(
        db, current_user, request.project_id, PermissionResource.projects, PermissionAction.edit
    )
    content = await file.read()
    if len(content) > MAX_CSV_SIZE:
        raise HTTPException(status_code=400, detail=f"文件过大 (最大 {MAX_CSV_SIZE // (1024 * 1024)}MB)")
    headers, rows = _parse_csv(content)

    if not request.column_mapping:
        raise HTTPException(status_code=400, detail="请提供列映射")

    # Verify title mapping exists
    title_col = None
    for csv_col, field in request.column_mapping.items():
        if field == "title":
            title_col = csv_col
            break

    if not title_col:
        raise HTTPException(status_code=400, detail="必须有 'title' 列的映射")

    created = 0
    skipped = 0
    errors: list[str] = []

    # Get valid enum values
    valid_types = {e.value for e in WorkItemType}
    valid_statuses = {e.value for e in WorkItemStatus}
    valid_priorities = {e.value for e in WorkItemPriority}

    for idx, row in enumerate(rows, start=2):  # start=2 because row 1 is header
        try:
            title = (row.get(title_col) or "").strip()
            if not title:
                skipped += 1
                errors.append(f"第 {idx} 行: 标题为空，已跳过")
                continue

            work_item_data = {
                "title": title,
                "project_id": request.project_id,
                "reporter_id": current_user.id,
            }

            for csv_col, field in request.column_mapping.items():
                if field == "title":
                    continue
                value = (row.get(csv_col) or "").strip()
                if not value:
                    continue

                if field == "type":
                    work_item_data["type"] = value if value in valid_types else request.default_type
                elif field == "status":
                    work_item_data["status"] = value if value in valid_statuses else request.default_status
                elif field == "priority":
                    work_item_data["priority"] = value if value in valid_priorities else request.default_priority
                elif field in ("original_estimate", "remaining_estimate"):
                    try:
                        work_item_data[field] = float(value)
                    except ValueError:
                        errors.append(f"第 {idx} 行: {field} 值 '{value}' 不是有效数字")
                elif field in ("due_date", "start_date"):
                    try:
                        work_item_data[field] = date.fromisoformat(value)
                    except ValueError:
                        errors.append(f"第 {idx} 行: {field} 日期格式无效 '{value}'")
                elif field in VALID_FIELDS:
                    work_item_data[field] = value

            wi = WorkItem(**work_item_data)
            db.add(wi)
            created += 1

        except Exception as e:
            skipped += 1
            errors.append(f"第 {idx} 行: {str(e)}")

    await db.flush()

    return CSVImportResult(
        total_rows=len(rows),
        created=created,
        skipped=skipped,
        errors=errors[:50],  # Limit error messages
    )


@router.get("/csv/export")
async def csv_export(
    project_id: uuid.UUID,
    entity_type: str = "work_item",
    include_custom_fields: bool = True,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Export work items as CSV."""
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    if entity_type == "work_item":
        result = await db.execute(
            select(WorkItem)
            .where(WorkItem.project_id == project_id)
            .order_by(WorkItem.created_at)
        )
        items = result.scalars().all()

        # Standard columns
        headers = [
            "ID", "Title", "Type", "Status", "Priority", "Description",
            "Acceptance Criteria", "Start Date", "Due Date",
            "Original Estimate", "Remaining Estimate", "Completion %",
            "Tags", "Created At", "Updated At",
        ]

        # Add custom field columns
        custom_fields: list[CustomField] = []
        if include_custom_fields:
            cf_result = await db.execute(
                select(CustomField)
                .where(CustomField.project_id == project_id)
                .order_by(CustomField.sort_order)
            )
            custom_fields = list(cf_result.scalars().all())
            headers.extend([cf.name for cf in custom_fields])

        # Build rows
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(headers)

        # Batch-load all custom field values for these items in one query to
        # avoid an N+1 (one SELECT per work item) inside the row loop.
        cfv_by_item: dict[str, dict] = {}
        if custom_fields and items:
            item_ids = [wi.id for wi in items]
            all_cfv = (
                await db.execute(
                    select(CustomFieldValue).where(
                        CustomFieldValue.work_item_id.in_(item_ids)
                    )
                )
            ).scalars().all()
            for v in all_cfv:
                cfv_by_item.setdefault(v.work_item_id, {})[v.field_id] = v

        for wi in items:
            row = [
                str(wi.id),
                wi.title,
                wi.type,
                wi.status,
                wi.priority,
                wi.description or "",
                wi.acceptance_criteria or "",
                str(wi.start_date) if wi.start_date else "",
                str(wi.due_date) if wi.due_date else "",
                str(wi.original_estimate) if wi.original_estimate else "",
                str(wi.remaining_estimate) if wi.remaining_estimate else "",
                str(wi.completion_percentage),
                wi.tags or "",
                str(wi.created_at),
                str(wi.updated_at),
            ]

            # Custom field values
            if custom_fields:
                cfv_map = cfv_by_item.get(wi.id, {})

                for cf in custom_fields:
                    cfv = cfv_map.get(cf.id)
                    if cfv:
                        val = cfv.value_text or str(cfv.value_number or "") or str(cfv.value_date or "") or str(cfv.value_json or "")
                        row.append(val)
                    else:
                        row.append("")

            writer.writerow(row)

        output.seek(0)
        filename = f"work_items_{project_id}_{datetime.now().strftime('%Y%m%d')}.csv"

        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    raise HTTPException(status_code=400, detail=f"不支持的导出类型: {entity_type}")


@router.get("/csv/template")
async def csv_template(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Download a CSV template with project's custom fields."""
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    headers = [
        "title", "type", "status", "priority", "description",
        "acceptance_criteria", "start_date", "due_date",
        "original_estimate", "remaining_estimate", "tags",
    ]

    # Add custom fields
    cf_result = await db.execute(
        select(CustomField)
        .where(CustomField.project_id == project_id)
        .order_by(CustomField.sort_order)
    )
    custom_fields = list(cf_result.scalars().all())
    headers.extend([f"custom:{cf.field_key}" for cf in custom_fields])

    # Example row
    example = [
        "示例工作项", "task", "needs_triage", "medium",
        "这是一个示例描述", "验收标准示例", "2026-07-01", "2026-07-15",
        "8.0", "8.0", "example,template",
    ]
    example.extend(["" for _ in custom_fields])

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    writer.writerow(example)
    output.seek(0)

    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="import_template.csv"'},
    )
