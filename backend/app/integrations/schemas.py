"""Integration Pydantic schemas."""

import json
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, field_validator

from app.models.integration import IntegrationType

_SENSITIVE_CONFIG_KEYS = {
    "token",
    "secret",
    "webhook_secret",
    "password",
    "api_key",
    "client_secret",
    "private_key",
}


def _validate_required_checks(config: dict[str, Any] | None) -> dict[str, Any] | None:
    if config is None or "required_checks" not in config:
        return config
    names = config["required_checks"]
    if not isinstance(names, list) or not 1 <= len(names) <= 100:
        raise ValueError("required_checks must contain between 1 and 100 names")
    normalized = [name.strip() for name in names if isinstance(name, str)]
    if (
        len(normalized) != len(names)
        or any(not name or len(name) > 255 for name in normalized)
        or len(set(normalized)) != len(normalized)
    ):
        raise ValueError("required_checks names must be unique non-empty strings up to 255 chars")
    return {**config, "required_checks": normalized}


def _redact_config(value: Any, key: str = "") -> Any:
    if key.lower() in _SENSITIVE_CONFIG_KEYS and value:
        return "***"
    if isinstance(value, dict):
        return {k: _redact_config(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_config(item) for item in value]
    return value


class IntegrationCreate(BaseModel):
    project_id: uuid.UUID
    integration_type: IntegrationType
    name: str
    config: dict[str, Any] | None = None

    @field_validator("config", mode="before")
    @classmethod
    def serialize_config(cls, v: Any) -> dict[str, Any] | None:
        if isinstance(v, str):
            v = json.loads(v)
        if v is not None and not isinstance(v, dict):
            raise ValueError("integration config must be an object")
        return _validate_required_checks(v)


class IntegrationUpdate(BaseModel):
    name: str | None = None
    config: dict[str, Any] | None = None
    enabled: bool | None = None

    @field_validator("config", mode="before")
    @classmethod
    def serialize_config(cls, v: Any) -> dict[str, Any] | None:
        if isinstance(v, str):
            v = json.loads(v)
        if v is not None and not isinstance(v, dict):
            raise ValueError("integration config must be an object")
        return _validate_required_checks(v)


class IntegrationResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    integration_type: str
    name: str
    enabled: bool
    last_sync_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    config: dict[str, Any] | None = None

    model_config = {"from_attributes": True}

    @field_validator("config", mode="before")
    @classmethod
    def parse_config(cls, v: Any) -> dict[str, Any] | None:
        if isinstance(v, str):
            v = json.loads(v)
        if not isinstance(v, dict):
            return v
        return _redact_config(v)


class IntegrationCreateResponse(IntegrationResponse):
    webhook_token: str


class IntegrationEventResponse(BaseModel):
    id: uuid.UUID
    integration_id: uuid.UUID
    event_type: str
    external_id: str | None = None
    payload: dict[str, Any] | str | None = None
    processed: bool
    result: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}

    @field_validator("payload", mode="before")
    @classmethod
    def parse_payload(cls, v: Any) -> dict[str, Any] | str | None:
        if isinstance(v, str):
            try:
                return json.loads(v)
            except json.JSONDecodeError, ValueError:
                return v
        return v


class WebhookReceiveResponse(BaseModel):
    status: Literal["accepted"]
    delivery_id: str
    delivery_status: Literal["received", "processing", "processed", "retryable", "dead_letter"]
    processed: bool
    duplicated: bool
    replayed: bool


class IntegrationTestRequest(BaseModel):
    project_id: uuid.UUID
    integration_type: IntegrationType
    config: dict[str, Any]
