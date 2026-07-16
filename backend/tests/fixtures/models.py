"""Factory functions for creating test model instances."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from app.models.approval import ApprovalRequest, ApprovalStatus
from app.models.issue import Issue, IssueSeverity, IssueStatus
from app.models.project import Project, ProjectStatus
from app.models.release import Release
from app.models.user import User
from app.models.work_item import WorkItem


def create_test_user(id: uuid.UUID | None = None, **overrides) -> User:
    uid = id or uuid.uuid4()
    return User(
        id=uid,
        username=overrides.get("username", f"test_user_{uid.hex[:8]}"),
        email=overrides.get("email", f"user_{uid.hex[:8]}@test.com"),
        hashed_password=overrides.get("hashed_password", "$2b$12$test"),
        role=overrides.get("role", "admin"),
        is_active=overrides.get("is_active", True),
    )


def create_test_project(id: uuid.UUID | None = None, **overrides) -> Project:
    uid = id or uuid.uuid4()
    return Project(
        id=uid,
        name=overrides.get("name", f"Test Project {uid.hex[:8]}"),
        key=overrides.get("key", f"PROJ-{uid.hex[:4].upper()}"),
        description=overrides.get("description", "Test description"),
        status=overrides.get("status", ProjectStatus.active),
        owner_id=overrides.get("owner_id", uuid.uuid4()),
    )


def create_test_issue(project_id: uuid.UUID, **overrides) -> Issue:
    uid = overrides.get("id") or uuid.uuid4()
    return Issue(
        id=uid,
        issue_key=overrides.get("issue_key", f"ISS-{uid.hex[:4].upper()}"),
        summary=overrides.get("summary", "Test issue"),
        description=overrides.get("description", "Test description"),
        status=overrides.get("status", IssueStatus.open.value),
        priority=overrides.get("priority", "medium"),
        severity=overrides.get("severity", IssueSeverity.minor.value),
        issue_type=overrides.get("issue_type", "bug"),
        project_id=project_id,
        reporter_id=overrides.get("reporter_id", uuid.uuid4()),
        assignee_id=overrides.get("assignee_id"),
    )


def create_test_release(project_id: uuid.UUID, **overrides) -> Release:
    uid = overrides.get("id") or uuid.uuid4()
    return Release(
        id=uid,
        name=overrides.get("name", f"Release {uid.hex[:8]}"),
        version=overrides.get("version", "1.0.0"),
        description=overrides.get("description", ""),
        status=overrides.get("status", "planning"),
        project_id=project_id,
    )


def create_test_approval(project_id: uuid.UUID, **overrides) -> ApprovalRequest:
    uid = overrides.get("id") or uuid.uuid4()
    return ApprovalRequest(
        id=uid,
        title=overrides.get("title", "Test approval"),
        description=overrides.get("description", "Test description"),
        status=overrides.get("status", ApprovalStatus.pending.value),
        entity_type=overrides.get("entity_type", "work_item"),
        entity_id=overrides.get("entity_id", uid),
        project_id=project_id,
        requester_id=overrides.get("requester_id", uuid.uuid4()),
    )
