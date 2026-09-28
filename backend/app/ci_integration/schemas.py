"""CI/CD integration Pydantic schemas."""

import enum
import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class BuildStatusEvent(BaseModel):
    repo: str = ""
    branch: str = ""
    status: str = ""
    commit: str = ""
    build_url: str = ""
    duration: float | None = None
    check_name: str = ""
    provider_run_id: str = ""
    attempt_number: int = 1
    pull_request_numbers: list[int] = Field(default_factory=list)
    check_status: str = ""
    conclusion: str | None = None
    provider_created_at: datetime | None = None
    provider_updated_at: datetime | None = None
    completed_at: datetime | None = None


class RequiredCheckState(str, enum.Enum):
    missing = "missing"
    pending = "pending"
    passed = "passed"
    failed = "failed"
    unknown = "unknown"


class PublicationCheckState(str, enum.Enum):
    unknown = "unknown"
    pending = "pending"
    failed = "failed"
    stale = "stale"
    verified = "verified"


class RequiredCheckResult(BaseModel):
    name: str
    state: RequiredCheckState
    attempt_number: int | None = None
    head_sha: str | None = None
    conclusion: str | None = None
    details_url: str | None = None
    completed_at: datetime | None = None


class PublicationCheckSummary(BaseModel):
    publication_id: uuid.UUID
    repository_id: uuid.UUID
    pull_request_number: int | None
    expected_head_sha: str | None
    observed_head_sha: str | None
    state: PublicationCheckState
    required_checks: list[str]
    checks: list[RequiredCheckResult]
    missing_checks: list[str]
    pending_checks: list[str]
    failed_checks: list[str]
    unknown_checks: list[str]
    updated_at: datetime | None = None
