"""Custom field API schemas."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel

from app.models.custom_field import CustomFieldType


class CustomFieldCreate(BaseModel):
    project_id: uuid.UUID
    name: str
    field_key: str
    field_type: CustomFieldType = CustomFieldType.text
    options: dict | None = None
    required: bool = False
    default_value: str | None = None
    description: str | None = None
    sort_order: int = 0


class CustomFieldUpdate(BaseModel):
    name: str | None = None
    field_type: CustomFieldType | None = None
    options: dict | None = None
    required: bool | None = None
    default_value: str | None = None
    description: str | None = None
    sort_order: int | None = None


class CustomFieldResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    field_key: str
    field_type: str
    options: dict | None = None
    required: bool
    default_value: str | None = None
    description: str | None = None
    sort_order: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class CustomFieldValueCreate(BaseModel):
    field_id: uuid.UUID
    value_text: str | None = None
    value_number: float | None = None
    value_date: date | None = None
    value_json: dict | None = None


class CustomFieldValueUpdate(BaseModel):
    value_text: str | None = None
    value_number: float | None = None
    value_date: date | None = None
    value_json: dict | None = None


class CustomFieldValueResponse(BaseModel):
    id: uuid.UUID
    work_item_id: uuid.UUID
    field_id: uuid.UUID
    value_text: str | None = None
    value_number: float | None = None
    value_date: date | None = None
    value_json: dict | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
