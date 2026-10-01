"""Import/Export router: CSV and Excel import/export for work items."""

import csv
import io
import uuid
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import ValidationError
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
)
from app.models.custom_field import CustomField, CustomFieldValue
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemPriority, WorkItemStatus, WorkItemType

from app.work_items.keys import allocate_work_item_number

router = APIRouter(prefix="/import-export", tags=["import-export"])


def _csv_import_request(request: str = Form(...)) -> CSVImportRequest:
    """Decode the JSON form field used by the CSV import screen."""
    try:
        return CSVImportRequest.model_validate_json(request)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422, detail=exc.errors(include_context=False)
        ) from exc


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


def _parse_csv(
    content: bytes, encoding: str = "utf-8"
) -> tuple[list[str], list[dict[str, Any]]]:
    """Parse CSV content and return (headers, rows)."""
    text = content.decode(encoding)
    reader = csv.DictReader(io.StringIO(text))
    headers = list(reader.fieldnames or [])
    rows = [dict(row) for row in reader]
    return headers, rows


async def _read_csv_upload(file: UploadFile) -> tuple[list[str], list[dict[str, Any]]]:
    """Read an uploaded CSV, enforcing the size limit."""
    content = await file.read()
    if len(content) > MAX_CSV_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"文件过大 (最大 {MAX_CSV_SIZE // (1024 * 1024)}MB)",
        )
    return _parse_csv(content)


# Mapped enum fields: (valid values, request default attr)
_ENUM_FIELD_SPECS: dict[str, tuple[frozenset[str], str]] = {
    "type": (frozenset(e.value for e in WorkItemType), "default_type"),
    "status": (frozenset(e.value for e in WorkItemStatus), "default_status"),
    "priority": (frozenset(e.value for e in WorkItemPriority), "default_priority"),
}


def _coerce_import_value(
    field: str, value: str, request: CSVImportRequest
) -> tuple[Any | None, str | None]:
    """Convert one mapped CSV value; returns (converted, error_message)."""
    enum_spec = _ENUM_FIELD_SPECS.get(field)
    if enum_spec:
        valid_values, default_attr = enum_spec
        fallback = getattr(request, default_attr)
        return (value if value in valid_values else fallback), None
    if field in ("original_estimate", "remaining_estimate"):
        try:
            return float(value), None
        except ValueError:
            return None, f"{field} 值 '{value}' 不是有效数字"
    if field in ("due_date", "start_date"):
        try:
            return date.fromisoformat(value), None
        except ValueError:
            return None, f"{field} 日期格式无效 '{value}'"
    if field in VALID_FIELDS:
        return value, None
    return None, None


def _work_item_from_csv_row(
    row: dict[str, Any],
    title_col: str,
    request: CSVImportRequest,
    reporter_id: uuid.UUID,
) -> tuple[WorkItem | None, list[str]]:
    """Build a WorkItem from one CSV row.

    Returns ``(item, row_errors)``; ``item`` is None only when the title is
    empty. Field-level conversion problems are reported as errors while the
    item is still created, mirroring the historical import behavior.
    """
    title = (row.get(title_col) or "").strip()
    if not title:
        return None, ["标题为空，已跳过"]

    data: dict[str, Any] = {
        "title": title,
        "project_id": request.project_id,
        "reporter_id": reporter_id,
    }
    errors: list[str] = []
    for csv_col, field in request.column_mapping.items():
        if field == "title":
            continue
        value = (row.get(csv_col) or "").strip()
        if not value:
            continue
        converted, error = _coerce_import_value(field, value, request)
        if error:
            errors.append(error)
            continue
        if converted is not None:
            data[field] = converted
    return WorkItem(**data), errors


FIELD_KEYWORDS: dict[str, list[str]] = {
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


def _suggest_column_mappings(headers: list[str]) -> dict[str, str]:
    """Map each header to its best-matching work-item field."""
    normalized = [header.lower().strip() for header in headers]
    suggestions: dict[str, str] = {}
    for field, keywords in FIELD_KEYWORDS.items():
        lowered = [k.lower() for k in keywords]
        for header, normalized_header in zip(headers, normalized):
            if normalized_header in lowered:
                suggestions[header] = field
                break
    return suggestions


@router.post("/csv/preview", response_model=CSVImportPreview)
async def csv_import_preview(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Preview CSV file before import. Shows column mapping suggestions."""
    if not file.filename or not file.filename.endswith((".csv", ".tsv")):
        raise HTTPException(status_code=400, detail="仅支持 CSV/TSV 文件")

    headers, rows = await _read_csv_upload(file)

    if not headers:
        raise HTTPException(status_code=400, detail="CSV 文件为空或格式错误")

    suggestions = _suggest_column_mappings(headers)
    errors: list[str] = []
    if not any(suggestions.get(h) == "title" for h in headers):
        errors.append("未找到标题列，请确保有一列映射到 'title'")

    return CSVImportPreview(
        filename=file.filename or "unknown.csv",
        total_rows=len(rows),
        columns=headers,
        preview_rows=rows[:5],
        errors=errors,
    )


@router.post("/csv/import", response_model=CSVImportResult)
async def csv_import(
    request: CSVImportRequest = Depends(_csv_import_request),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Import work items from CSV file."""
    await ensure_project_permission(
        db, current_user, request.project_id, PermissionResource.projects, PermissionAction.edit
    )
    _headers, rows = await _read_csv_upload(file)

    title_col = _title_column(request)

    created = 0
    skipped = 0
    errors: list[str] = []

    for idx, row in enumerate(rows, start=2):  # start=2 because row 1 is header
        try:
            work_item, row_errors = _work_item_from_csv_row(
                row, title_col, request, current_user.id
            )
            if work_item is None:
                skipped += 1
                errors.append(f"第 {idx} 行: {row_errors[0]}")
                continue
            errors.extend(f"第 {idx} 行: {error}" for error in row_errors)
            work_item.number = await allocate_work_item_number(db, request.project_id)
            db.add(work_item)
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


def _title_column(request: CSVImportRequest) -> str:
    """Resolve the mapped title column or fail the import."""
    if not request.column_mapping:
        raise HTTPException(status_code=400, detail="请提供列映射")
    for csv_col, field in request.column_mapping.items():
        if field == "title":
            return csv_col
    raise HTTPException(status_code=400, detail="必须有 'title' 列的映射")


EXPORT_HEADERS = [
    "ID", "Title", "Type", "Status", "Priority", "Description",
    "Acceptance Criteria", "Start Date", "Due Date",
    "Original Estimate", "Remaining Estimate", "Completion %",
    "Tags", "Created At", "Updated At",
]


async def _load_export_custom_fields(
    db: AsyncSession, project_id: uuid.UUID
) -> list[CustomField]:
    result = await db.execute(
        select(CustomField)
        .where(CustomField.project_id == project_id)
        .order_by(CustomField.sort_order)
    )
    return list(result.scalars().all())


async def _load_custom_field_values(
    db: AsyncSession, items: list[WorkItem], custom_fields: list[CustomField]
) -> dict[uuid.UUID, dict[uuid.UUID, CustomFieldValue]]:
    """Batch-load all custom field values in one query to avoid an N+1."""
    if not custom_fields or not items:
        return {}
    item_ids = [wi.id for wi in items]
    all_values = (
        await db.execute(
            select(CustomFieldValue).where(CustomFieldValue.work_item_id.in_(item_ids))
        )
    ).scalars().all()
    by_item: dict[uuid.UUID, dict[uuid.UUID, CustomFieldValue]] = {}
    for value in all_values:
        by_item.setdefault(value.work_item_id, {})[value.field_id] = value
    return by_item


def _custom_field_cell(value: CustomFieldValue) -> str:
    return (
        value.value_text
        or str(value.value_number or "")
        or str(value.value_date or "")
        or str(value.value_json or "")
    )


def _fmt_date(value) -> str:
    return value.isoformat() if value else ""


def _fmt_number(value) -> str:
    return str(value) if value else ""


def _work_item_row(
    wi: WorkItem,
    custom_fields: list[CustomField],
    values_by_item: dict[uuid.UUID, dict[uuid.UUID, CustomFieldValue]],
) -> list[str]:
    row = [
        str(wi.id),
        wi.title,
        wi.type,
        wi.status,
        wi.priority,
        wi.description or "",
        wi.acceptance_criteria or "",
        _fmt_date(wi.start_date),
        _fmt_date(wi.due_date),
        _fmt_number(wi.original_estimate),
        _fmt_number(wi.remaining_estimate),
        str(wi.completion_percentage),
        wi.tags or "",
        str(wi.created_at),
        str(wi.updated_at),
    ]
    if custom_fields:
        item_values = values_by_item.get(wi.id, {})
        for cf in custom_fields:
            cfv = item_values.get(cf.id)
            row.append(_custom_field_cell(cfv) if cfv else "")
    return row


async def _export_work_items_csv(
    db: AsyncSession, project_id: uuid.UUID, include_custom_fields: bool
) -> StreamingResponse:
    result = await db.execute(
        select(WorkItem)
        .where(WorkItem.project_id == project_id)
        .order_by(WorkItem.created_at)
    )
    items = list(result.scalars().all())

    custom_fields = await _load_export_custom_fields(db, project_id) if include_custom_fields else []
    headers = list(EXPORT_HEADERS) + [cf.name for cf in custom_fields]
    values_by_item = await _load_custom_field_values(db, items, custom_fields)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    for wi in items:
        writer.writerow(_work_item_row(wi, custom_fields, values_by_item))
    output.seek(0)
    filename = f"work_items_{project_id}_{datetime.now().strftime('%Y%m%d')}.csv"

    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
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
        return await _export_work_items_csv(db, project_id, include_custom_fields)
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
