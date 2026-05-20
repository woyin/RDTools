"""Attachment Pydantic schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel


class AttachmentUpload(BaseModel):
    entity_type: str
    entity_id: uuid.UUID


class AttachmentResponse(BaseModel):
    id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    uploaded_by: uuid.UUID
    filename: str
    content_type: str
    file_size: int
    storage_path: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
