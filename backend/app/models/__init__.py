"""Models package - import all models for Alembic discovery."""

from app.models.activity import ActivityLog
from app.models.approval import ApprovalEntityType, ApprovalRequest, ApprovalStatus
from app.models.automation import (
    AutomationAction,
    AutomationRule,
    AutomationRun,
    AutomationRunStatus,
    AutomationTrigger,
)
from app.models.base import BaseModelMixin
from app.models.comment import Comment
from app.models.issue import (
    Issue,
    IssuePriority,
    IssueSeverity,
    IssueStatus,
    IssueType,
)
from app.models.notification import (
    Notification,
    NotificationChannel,
    NotificationChannelType,
    NotificationStatus,
)
from app.models.permission import PermissionAction, PermissionResource, RolePermission
from app.models.portfolio import Portfolio, PortfolioStatus
from app.models.process import (
    DevelopmentProcess,
    ProcessMethodology,
    ProcessStage,
    ProcessStageType,
    ProcessStatus,
)
from app.models.project import Project, ProjectStatus
from app.models.release import Release, ReleaseItem, ReleaseItemStatus, ReleaseStatus
from app.models.repository import Repository
from app.models.requirement import (
    Requirement,
    RequirementPriority,
    RequirementStatus,
    RequirementType,
)
from app.models.sprint import (
    Sprint,
    SprintItem,
    SprintItemStatus,
    SprintItemType,
    SprintStatus,
)
from app.models.team import (
    MemberRole,
    ProjectMember,
    ProjectTeam,
    Team,
    TeamMember,
    TeamRole,
    TeamStatus,
)
from app.models.test_case import TestCase, TestCasePriority, TestCaseStatus, TestCaseType
from app.models.test_run import (
    TestRun,
    TestRunResult,
    TestRunResultStatus,
    TestRunStatus,
)
from app.models.user import User, UserRole
from app.models.wiki import WikiComment, WikiPage, WikiPageVersion, WikiSpace
from app.models.work_item import (
    IntakeSource,
    IntakeSourceType,
    WorkItem,
    WorkItemLink,
    WorkItemLinkType,
    WorkItemPriority,
    WorkItemStatus,
    WorkItemType,
)
from app.models.workflow import WorkflowEntityType, WorkflowTransition

__all__ = [
    "ActivityLog",
    "ApprovalEntityType",
    "ApprovalRequest",
    "ApprovalStatus",
    "AutomationAction",
    "AutomationRule",
    "AutomationRun",
    "AutomationRunStatus",
    "AutomationTrigger",
    "BaseModelMixin",
    "Comment",
    "DevelopmentProcess",
    "IntakeSource",
    "IntakeSourceType",
    "Issue",
    "IssuePriority",
    "IssueSeverity",
    "IssueStatus",
    "IssueType",
    "MemberRole",
    "Notification",
    "NotificationChannel",
    "NotificationChannelType",
    "NotificationStatus",
    "PermissionAction",
    "PermissionResource",
    "Portfolio",
    "PortfolioStatus",
    "ProcessMethodology",
    "ProcessStage",
    "ProcessStageType",
    "ProcessStatus",
    "Project",
    "ProjectMember",
    "ProjectStatus",
    "ProjectTeam",
    "Release",
    "ReleaseItem",
    "ReleaseItemStatus",
    "ReleaseStatus",
    "Repository",
    "Requirement",
    "RequirementPriority",
    "RequirementStatus",
    "RequirementType",
    "RolePermission",
    "Sprint",
    "SprintItem",
    "SprintItemStatus",
    "SprintItemType",
    "SprintStatus",
    "Team",
    "TeamMember",
    "TeamRole",
    "TeamStatus",
    "TestCase",
    "TestCasePriority",
    "TestCaseStatus",
    "TestCaseType",
    "TestRun",
    "TestRunResult",
    "TestRunResultStatus",
    "TestRunStatus",
    "User",
    "UserRole",
    "WikiComment",
    "WikiPage",
    "WikiPageVersion",
    "WikiSpace",
    "WorkItem",
    "WorkItemLink",
    "WorkItemLinkType",
    "WorkItemPriority",
    "WorkItemStatus",
    "WorkItemType",
    "WorkflowEntityType",
    "WorkflowTransition",
]
