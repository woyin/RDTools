"""API contracts for the external-publication intent ledger."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from app.models.delivery_publication import DeliveryPublicationStatus


class PublicationIntentCreate(BaseModel):
    operation_id: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ]
    project_id: uuid.UUID
    repository_id: uuid.UUID
    artifact_id: uuid.UUID
    approval_id: uuid.UUID
    target_branch: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
    ]

    @field_validator("target_branch")
    @classmethod
    def validate_target_branch(cls, value: str) -> str:
        forbidden = set(" ~^:?*[\\")
        parts = value.split("/")
        if (
            value.startswith(("/", "-"))
            or value == "@"
            or value.endswith("/")
            or "//" in value
            or ".." in value
            or "@{" in value
            or any(ord(char) < 32 or ord(char) == 127 or char in forbidden for char in value)
            or any(
                part.startswith(".") or part.endswith(".") or part.lower().endswith(".lock")
                for part in parts
            )
        ):
            raise ValueError("target_branch 不是有效的 Git 分支名")
        return value


class PublicationIntentResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    repository_id: uuid.UUID
    artifact_id: uuid.UUID
    approval_id: uuid.UUID
    operation_id: str
    external_marker: str
    provider: str
    target_branch: str
    publication_branch: str
    head_revision: str | None
    target_tree: str
    artifact_sha256: str
    workspace_tree_digest: str
    status: DeliveryPublicationStatus
    attempt_count: int
    provider_pr_id: str | None
    provider_pr_url: str | None
    error_code: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
