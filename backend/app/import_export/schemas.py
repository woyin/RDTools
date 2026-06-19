"""Import/Export Pydantic schemas."""

import uuid
from pydantic import BaseModel


class CSVImportPreview(BaseModel):
    """Preview of CSV import before committing."""
    filename: str
    total_rows: int
    columns: list[str]
    preview_rows: list[dict]
    errors: list[str] = []


class CSVImportRequest(BaseModel):
    project_id: uuid.UUID
    column_mapping: dict[str, str]  # CSV column -> work item field
    default_type: str = "task"
    default_priority: str = "medium"
    default_status: str = "needs_triage"
    skip_header: bool = True


class CSVImportResult(BaseModel):
    total_rows: int
    created: int
    skipped: int
    errors: list[str]


class ExportRequest(BaseModel):
    project_id: uuid.UUID | None = None
    entity_type: str = "work_item"  # work_item, issue, requirement
    filters: dict | None = None
    format: str = "csv"  # csv, excel
    include_custom_fields: bool = True
