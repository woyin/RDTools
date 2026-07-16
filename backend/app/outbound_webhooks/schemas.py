"""Outbound webhook Pydantic schemas."""

import json
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, computed_field, field_validator


class OutboundWebhookCreate(BaseModel):
    project_id: uuid.UUID
    name: str
    url: str
    secret: str | None = None
    events: list[str] | None = None
    headers: dict[str, str] | None = None
    enabled: bool = True

    @field_validator("events", mode="before")
    @classmethod
    def serialize_events(cls, v: Any) -> list[str] | None:
        if isinstance(v, str):
            return json.loads(v)
        return v

    @field_validator("headers", mode="before")
    @classmethod
    def serialize_headers(cls, v: Any) -> dict[str, str] | None:
        if isinstance(v, str):
            return json.loads(v)
        return v


class OutboundWebhookUpdate(BaseModel):
    name: str | None = None
    url: str | None = None
    secret: str | None = None
    events: list[str] | None = None
    headers: dict[str, str] | None = None
    enabled: bool | None = None

    @field_validator("events", mode="before")
    @classmethod
    def serialize_events(cls, v: Any) -> list[str] | None:
        if isinstance(v, str):
            return json.loads(v)
        return v

    @field_validator("headers", mode="before")
    @classmethod
    def serialize_headers(cls, v: Any) -> dict[str, str] | None:
        if isinstance(v, str):
            return json.loads(v)
        return v


class OutboundWebhookResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    url: str
    secret: str | None = Field(default=None, exclude=True)
    events: list[str] | None = None
    headers: dict[str, str] | None = None
    enabled: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

    @computed_field
    @property
    def secret_configured(self) -> bool:
        return bool(self.secret)

    @field_validator("events", mode="before")
    @classmethod
    def parse_events(cls, v: Any) -> list[str] | None:
        if isinstance(v, str):
            return json.loads(v)
        return v

    @field_validator("headers", mode="before")
    @classmethod
    def parse_headers(cls, v: Any) -> dict[str, str] | None:
        if isinstance(v, str):
            return json.loads(v)
        return v


class WebhookDeliveryLogResponse(BaseModel):
    id: uuid.UUID
    webhook_id: uuid.UUID
    event_type: str
    payload: str | None = None
    status_code: int | None = None
    response_body: str | None = None
    success: bool
    attempts: int
    delivered_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class WebhookTestRequest(BaseModel):
    url: str
    secret: str | None = None
    headers: dict[str, str] | None = None
    payload: dict[str, Any]
