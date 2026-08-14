"""Custom field CRUD router."""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.custom_field import CustomField, CustomFieldValue
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.custom_fields.schemas import (
    CustomFieldCreate,
    CustomFieldResponse,
    CustomFieldUpdate,
    CustomFieldValueCreate,
    CustomFieldValueResponse,
)

router = APIRouter(prefix="/custom-fields", tags=["自定义字段"])


def _field_to_response(field: CustomField) -> dict:
    """Convert ORM object to response dict, deserializing JSON text columns."""
    opts = field.options
    if isinstance(opts, str):
        try:
            opts = json.loads(opts)
        except (json.JSONDecodeError, TypeError):
            opts = None
    return {
        "id": field.id,
        "project_id": field.project_id,
        "name": field.name,
        "field_key": field.field_key,
        "field_type": field.field_type,
        "options": opts,
        "required": field.required,
        "default_value": field.default_value,
        "description": field.description,
        "sort_order": field.sort_order,
        "created_at": field.created_at,
        "updated_at": field.updated_at,
    }


def _value_to_response(val: CustomFieldValue) -> dict:
    """Convert ORM value object to response dict, deserializing JSON text."""
    vjson = val.value_json
    if isinstance(vjson, str):
        try:
            vjson = json.loads(vjson)
        except (json.JSONDecodeError, TypeError):
            vjson = None
    return {
        "id": val.id,
        "work_item_id": val.work_item_id,
        "field_id": val.field_id,
        "value_text": val.value_text,
        "value_number": val.value_number,
        "value_date": val.value_date,
        "value_json": vjson,
        "created_at": val.created_at,
        "updated_at": val.updated_at,
    }


@router.get("/", response_model=list[CustomFieldResponse])
async def list_custom_fields(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, project_id, PermissionResource.projects, PermissionAction.view
    )
    result = await db.execute(
        select(CustomField)
        .where(CustomField.project_id == project_id)
        .order_by(CustomField.sort_order, CustomField.created_at)
    )
    return [_field_to_response(f) for f in result.scalars().all()]


@router.post("/", response_model=CustomFieldResponse, status_code=status.HTTP_201_CREATED)
async def create_custom_field(
    data: CustomFieldCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await ensure_project_permission(
        db, current_user, data.project_id, PermissionResource.projects, PermissionAction.administer
    )
    # Check for duplicate field_key within project
    existing = await db.execute(
        select(CustomField).where(
            CustomField.project_id == data.project_id,
            CustomField.field_key == data.field_key,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="字段标识已存在")
    field = CustomField(
        project_id=data.project_id,
        name=data.name,
        field_key=data.field_key,
        field_type=data.field_type.value,
        options=json.dumps(data.options, ensure_ascii=False) if data.options else None,
        required=data.required,
        default_value=data.default_value,
        description=data.description,
        sort_order=data.sort_order,
    )
    db.add(field)
    await db.flush()
    await db.refresh(field)
    return _field_to_response(field)


@router.put("/{field_id}", response_model=CustomFieldResponse)
async def update_custom_field(
    field_id: uuid.UUID,
    data: CustomFieldUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(CustomField).where(CustomField.id == field_id))
    field = result.scalar_one_or_none()
    if not field:
        raise HTTPException(status_code=404, detail="自定义字段不存在")
    await ensure_project_permission(
        db, current_user, field.project_id, PermissionResource.projects, PermissionAction.administer
    )
    update_data = data.model_dump(exclude_unset=True)
    if "field_type" in update_data and update_data["field_type"] is not None:
        update_data["field_type"] = update_data["field_type"].value
    if "options" in update_data and update_data["options"] is not None:
        update_data["options"] = json.dumps(update_data["options"], ensure_ascii=False)
    for attr, value in update_data.items():
        setattr(field, attr, value)
    await db.flush()
    await db.refresh(field)
    return _field_to_response(field)


@router.delete("/{field_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_custom_field(
    field_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(CustomField).where(CustomField.id == field_id))
    field = result.scalar_one_or_none()
    if not field:
        raise HTTPException(status_code=404, detail="自定义字段不存在")
    await ensure_project_permission(
        db, current_user, field.project_id, PermissionResource.projects, PermissionAction.administer
    )
    await db.delete(field)
    await db.flush()
    return None


# --- Custom field values for work items ---


def _apply_custom_field_value(value_row: CustomFieldValue, item: CustomFieldValueCreate) -> None:
    """Update an existing value row from the request (None = leave as-is)."""
    if item.value_text is not None:
        value_row.value_text = item.value_text
    if item.value_number is not None:
        value_row.value_number = item.value_number
    if item.value_date is not None:
        value_row.value_date = item.value_date
    if item.value_json is not None:
        value_row.value_json = json.dumps(item.value_json, ensure_ascii=False)


def _new_custom_field_value(
    work_item_id: uuid.UUID, item: CustomFieldValueCreate
) -> CustomFieldValue:
    return CustomFieldValue(
        work_item_id=work_item_id,
        field_id=item.field_id,
        value_text=item.value_text,
        value_number=item.value_number,
        value_date=item.value_date,
        value_json=json.dumps(item.value_json, ensure_ascii=False) if item.value_json else None,
    )


@router.post("/work-items/{work_item_id}/values", response_model=list[CustomFieldValueResponse], status_code=status.HTTP_201_CREATED)
async def set_custom_field_values(
    work_item_id: uuid.UUID,
    values: list[CustomFieldValueCreate],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upsert custom field values for a work item.

    Loads all existing values for the referenced field IDs in one query
    instead of one SELECT per value (avoids an N+1 on bulk upsert).
    """
    field_ids = [item.field_id for item in values]
    existing_by_field: dict = {}
    if field_ids:
        for row in (
            await db.execute(
                select(CustomFieldValue).where(
                    CustomFieldValue.work_item_id == work_item_id,
                    CustomFieldValue.field_id.in_(field_ids),
                )
            )
        ).scalars().all():
            existing_by_field[row.field_id] = row

    results = []
    for item in values:
        value_row = existing_by_field.get(item.field_id)
        if value_row:
            _apply_custom_field_value(value_row, item)
        else:
            value_row = _new_custom_field_value(work_item_id, item)
            db.add(value_row)
        results.append(value_row)
    await db.flush()
    for r in results:
        await db.refresh(r)
    return [_value_to_response(r) for r in results]


@router.get("/work-items/{work_item_id}/values", response_model=list[CustomFieldValueResponse])
async def get_custom_field_values(
    work_item_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(CustomFieldValue).where(CustomFieldValue.work_item_id == work_item_id)
    )
    return [_value_to_response(v) for v in result.scalars().all()]
