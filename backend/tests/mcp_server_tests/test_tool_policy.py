"""Tests for MCP tool authorization policies (A16)."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User, UserRole
from app.models.work_item import WorkItem
from mcp_server.tool_policy import (
    ToolPolicy,
    authorize_tool_call,
    register_policy,
)


async def _world(db: AsyncSession, *, admin: bool = False):
    owner = User(
        username=f"pol-owner-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    caller = User(
        username=f"pol-caller-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        role=UserRole.admin.value if admin else UserRole.developer.value,
    )
    db.add_all([owner, caller])
    await db.flush()
    project = Project(
        name=f"Pol-{uuid.uuid4().hex[:6]}",
        key=f"L{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=caller.id))
    await db.flush()
    item = WorkItem(
        title="policy item", project_id=project.id, reporter_id=owner.id
    )
    db.add(item)
    await db.flush()
    return owner, caller, project, item


def _setup_policies() -> None:
    register_policy(
        "create_widget",
        ToolPolicy(
            resource="work_items",
            action="create",
            project_source="argument",
        ),
    )
    register_policy(
        "read_widget",
        ToolPolicy(
            resource="work_items",
            action="view",
            project_source="object",
            model=WorkItem,
            object_id_argument="item_id",
        ),
    )
    register_policy(
        "list_widgets",
        ToolPolicy(
            resource="work_items",
            action="view",
            collection=True,
        ),
    )


@pytest.mark.asyncio
async def test_unknown_policy_denied(db_session, seed_user):
    verdict = await authorize_tool_call(db_session, seed_user, "never_registered", {})
    assert verdict.allowed is False
    assert "未登记授权策略" in verdict.error


@pytest.mark.asyncio
async def test_argument_project_checked_against_membership_and_scope(
    db_session, seed_user
):
    _setup_policies()
    owner, caller, project, _ = await _world(db_session)

    allowed = await authorize_tool_call(
        db_session, caller, "create_widget", {"project_id": str(project.id)}
    )
    assert allowed.allowed is True

    # A non-member caller is denied by project permission.
    outsider = User(
        username=f"pol-out-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(outsider)
    await db_session.flush()
    denied = await authorize_tool_call(
        db_session, outsider, "create_widget", {"project_id": str(project.id)}
    )
    assert denied.allowed is False
    assert denied.error is not None


@pytest.mark.asyncio
async def test_object_project_resolved_from_stored_record(db_session, seed_user):
    _setup_policies()
    owner, caller, project, item = await _world(db_session)

    # The stored record's project wins: caller is a member, allowed.
    verdict = await authorize_tool_call(
        db_session, caller, "read_widget", {"item_id": str(item.id)}
    )
    assert verdict.allowed is True

    # Declared project contradicting the object's project is denied.
    other = Project(
        name=f"Other-{uuid.uuid4().hex[:6]}",
        key=f"O{uuid.uuid4().hex[:6].upper()}",
        owner_id=caller.id,
    )
    db_session.add(other)
    await db_session.flush()
    mismatch = await authorize_tool_call(
        db_session,
        caller,
        "read_widget",
        {"item_id": str(item.id), "project_id": str(other.id)},
    )
    assert mismatch.allowed is False
    assert "不一致" in mismatch.error

    # Missing object is denied without leaking project details.
    missing = await authorize_tool_call(
        db_session, caller, "read_widget", {"item_id": str(uuid.uuid4())}
    )
    assert missing.allowed is False
    assert "不存在" in missing.error


@pytest.mark.asyncio
async def test_collection_verdict_carries_scope_filter(db_session, seed_user):
    from app.core.execution_context import ExecutionContext
    from app.core.execution_context import set_execution_context

    _setup_policies()
    owner, caller, project, _ = await _world(db_session)

    # Unrestricted: no filter injected (membership still applies in query).
    verdict = await authorize_tool_call(db_session, caller, "list_widgets", {})
    assert verdict.allowed is True
    assert verdict.authorized_project_ids is None

    foreign_project = Project(
        name=f"Far-{uuid.uuid4().hex[:6]}",
        key=f"F{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db_session.add(foreign_project)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=foreign_project.id, user_id=caller.id))
    token = set_execution_context(
        ExecutionContext.from_authentication(
            caller,
            entrypoint="mcp",
            scopes={"projects": [str(project.id)], "entities": []},
        )
    )
    try:
        scoped = await authorize_tool_call(db_session, caller, "list_widgets", {})
    finally:
        from app.core.execution_context import reset_execution_context
        reset_execution_context(token)

    # The authorized set is the scope intersection, resolved BEFORE querying.
    assert scoped.allowed is True
    assert scoped.authorized_project_ids == frozenset({str(project.id)})


@pytest.mark.asyncio
async def test_object_outside_scope_denied_even_for_member(db_session, seed_user):
    from app.core.execution_context import ExecutionContext
    from app.core.execution_context import (
        reset_execution_context,
        set_execution_context,
    )

    _setup_policies()
    owner, caller, project, item = await _world(db_session)
    token = set_execution_context(
        ExecutionContext.from_authentication(
            caller,
            entrypoint="mcp",
            scopes={"projects": ["not-this-project"], "entities": []},
        )
    )
    try:
        verdict = await authorize_tool_call(
            db_session, caller, "read_widget", {"item_id": str(item.id)}
        )
    finally:
        reset_execution_context(token)
    assert verdict.allowed is False
    assert "scope" in verdict.error


# --- A17: the four planning domains are registered with real project rules ----


def test_planning_domains_registered():
    """Every tool of the four planning domains has a declared policy."""
    import mcp_server.tools.projects  # noqa: F401  (registrations run at import)
    import mcp_server.tools.requirements  # noqa: F401
    import mcp_server.tools.sprints  # noqa: F401
    import mcp_server.tools.work_items  # noqa: F401
    from mcp_server.tool_policy import registered_policies

    expected = {
        # work items
        "list_work_items", "get_work_item", "create_work_item",
        "update_work_item", "delete_work_item", "transition_work_item",
        "assign_work_item", "bulk_update_work_items", "bulk_transition_work_items",
        # projects
        "list_projects", "get_project", "create_project", "update_project",
        "delete_project",
        # requirements
        "list_requirements", "get_requirement", "create_requirement",
        "update_requirement", "delete_requirement",
        # sprints
        "list_sprints", "get_sprint", "create_sprint", "update_sprint",
        "delete_sprint", "start_sprint", "close_sprint",
    }
    assert expected.issubset(set(registered_policies()))


def test_object_policies_reference_resolvable_models():
    import mcp_server.tools.projects  # noqa: F401
    import mcp_server.tools.requirements  # noqa: F401
    import mcp_server.tools.sprints  # noqa: F401
    import mcp_server.tools.work_items  # noqa: F401
    """object 型策略必须给出可解析真实项目的模型与参数名。"""
    from app.models.sprint import Sprint
    from app.models.work_item import WorkItem
    from mcp_server.tool_policy import get_policy

    assert get_policy("get_work_item").model is WorkItem
    assert get_policy("get_sprint").model is Sprint
    assert get_policy("update_sprint").object_id_argument == "sprint_id"
    assert get_policy("start_sprint").project_source == "object"
    # JR-M08: requirement tools answer a static "moved to work items" message
    # without touching stored objects, so their policies degrade to plain
    # permission checks (no object model resolution).
    for name in ("get_requirement", "update_requirement", "delete_requirement"):
        policy = get_policy(name)
        assert policy is not None
        assert policy.model is None
        assert policy.resource == "requirements"


@pytest.mark.asyncio
@pytest.mark.asyncio
async def test_requirement_tool_authorization_after_merge(db_session, seed_user):
    import mcp_server.tools.requirements  # noqa: F401
    """JR-M08: requirement 工具降级为纯权限检查（工具本身不再读对象，返回迁移提示）。"""
    from mcp_server.tool_policy import authorize_tool_call
    from mcp_server.tools.requirements import get_requirement

    member = User(
        username=f"req-member-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(member)
    await db_session.flush()

    allowed = await authorize_tool_call(
        db_session, member, "get_requirement", {"requirement_id": str(uuid.uuid4())}
    )
    assert allowed.allowed is True

    # The tool itself surfaces the migration notice instead of entity data.
    from mcp_server.session import set_current_user

    set_current_user(member)
    result = await get_requirement(requirement_id=str(uuid.uuid4()))
    assert "并入" in result


@pytest.mark.asyncio
@pytest.mark.asyncio
async def test_work_item_transition_denied_for_outsider(db_session, seed_user):
    import mcp_server.tools.work_items  # noqa: F401
    """scope、角色、对象真实项目三者同时生效的拒绝样例。"""
    from app.core.execution_context import ExecutionContext
    from app.core.execution_context import (
        reset_execution_context,
        set_execution_context,
    )
    from mcp_server.tool_policy import authorize_tool_call

    owner, member, project, item = await _world(db_session)

    # Member without scope restriction: edit allowed by project role.
    allowed = await authorize_tool_call(
        db_session, member, "transition_work_item", {"item_id": str(item.id)}
    )
    assert allowed.allowed is True

    # Same member, scope excluding this project: denied by scope.
    token = set_execution_context(
        ExecutionContext.from_authentication(
            member,
            entrypoint="mcp",
            scopes={"projects": [], "entities": []} if False else {"projects": ["elsewhere"], "entities": []},
        )
    )
    try:
        scoped_denial = await authorize_tool_call(
            db_session, member, "transition_work_item", {"item_id": str(item.id)}
        )
    finally:
        reset_execution_context(token)
    assert scoped_denial.allowed is False
    assert "scope" in scoped_denial.error

    # Outsider: denied by project membership.
    outsider_denial = await authorize_tool_call(
        db_session, seed_user, "transition_work_item", {"item_id": str(item.id)}
    )
    assert outsider_denial.allowed is False


# --- A18: indirect (polymorphic) object domains --------------------------------


def test_indirect_domains_registered():
    import mcp_server.tools.attachments  # noqa: F401
    import mcp_server.tools.comments  # noqa: F401
    import mcp_server.tools.time_logs  # noqa: F401
    from mcp_server.tool_policy import POLYMORPHIC_PARENTS, registered_policies

    for name in ("list_comments", "create_comment", "update_comment",
                 "delete_comment", "list_attachments", "upload_attachment",
                 "list_time_logs", "create_time_log"):
        assert name in registered_policies()
    # Explicit polymorphic allow-list: unknown types never resolve.
    assert {"requirement", "issue", "work_item"}.issubset(set(POLYMORPHIC_PARENTS))


@pytest.mark.asyncio
async def test_comment_parent_resolves_real_project(db_session, seed_user):
    import mcp_server.tools.comments  # noqa: F401
    from mcp_server.tool_policy import authorize_tool_call

    owner, member, project, item = await _world(db_session)

    allowed = await authorize_tool_call(
        db_session,
        member,
        "create_comment",
        {"entity_type": "work_item", "entity_id": str(item.id), "content": "hi"},
    )
    assert allowed.allowed is True

    # Unknown polymorphic type denied even for a project member.
    unknown = await authorize_tool_call(
        db_session,
        member,
        "create_comment",
        {"entity_type": "secret_kind", "entity_id": str(item.id), "content": "hi"},
    )
    assert unknown.allowed is False
    assert "未知" in unknown.error

    # Cross-project parent: an outsider is denied; the parent's real project
    # governs, not the caller's claims.
    outsider = await authorize_tool_call(
        db_session,
        seed_user,
        "create_comment",
        {"entity_type": "work_item", "entity_id": str(item.id), "content": "hi"},
    )
    assert outsider.allowed is False


@pytest.mark.asyncio
async def test_time_log_resolves_project_via_work_item(db_session, seed_user):
    import mcp_server.tools.time_logs  # noqa: F401
    from mcp_server.tool_policy import authorize_tool_call

    owner, member, project, item = await _world(db_session)

    allowed = await authorize_tool_call(
        db_session,
        member,
        "create_time_log",
        {"work_item_id": str(item.id), "hours": 1.0},
    )
    assert allowed.allowed is True

    outsider = await authorize_tool_call(
        db_session,
        seed_user,
        "create_time_log",
        {"work_item_id": str(item.id), "hours": 1.0},
    )
    assert outsider.allowed is False


# --- A28: testing and release domains -----------------------------------------


def test_testing_and_release_domains_registered():
    import mcp_server.tools.releases  # noqa: F401
    import mcp_server.tools.test_cases  # noqa: F401
    import mcp_server.tools.test_runs  # noqa: F401
    from app.models.release import Release
    from app.models.test_case import TestCase
    from app.models.test_run import TestRun
    from mcp_server.tool_policy import get_policy, registered_policies

    for name in ("list_test_cases", "get_test_case", "create_test_case",
                 "update_test_case", "delete_test_case", "list_test_runs",
                 "get_test_run", "create_test_run", "update_test_run",
                 "delete_test_run", "list_releases", "get_release",
                 "create_release", "update_release", "delete_release",
                 "start_release", "generate_release_notes"):
        assert name in registered_policies(), name

    assert get_policy("get_test_case").model is TestCase
    assert get_policy("get_test_run").model is TestRun
    assert get_policy("start_release").model is Release
    # Indirect associations must resolve the object's real project.
    assert get_policy("get_test_case").project_source == "object"


@pytest.mark.asyncio
async def test_test_case_read_denied_across_projects(db_session, seed_user):
    """test_case 与项目的关系由存储记录决定，不跨项目可读。"""
    import mcp_server.tools.test_cases  # noqa: F401
    from app.models.test_case import TestCase
    from mcp_server.tool_policy import authorize_tool_call

    owner, member, project, _ = await _world(db_session)
    case = TestCase(project_id=project.id, title="case")
    db_session.add(case)
    await db_session.flush()

    member_verdict = await authorize_tool_call(
        db_session, member, "get_test_case", {"test_case_id": str(case.id)}
    )
    assert member_verdict.allowed is True

    outsider_verdict = await authorize_tool_call(
        db_session, seed_user, "get_test_case", {"test_case_id": str(case.id)}
    )
    assert outsider_verdict.allowed is False


# --- A29: configuration and risk domains --------------------------------------


def test_config_domains_registered():
    import mcp_server.tools.custom_fields  # noqa: F401
    import mcp_server.tools.dashboards  # noqa: F401
    import mcp_server.tools.integrations  # noqa: F401
    import mcp_server.tools.risks  # noqa: F401
    import mcp_server.tools.webhooks  # noqa: F401
    from mcp_server.tool_policy import get_policy, registered_policies

    for name in ("list_risks", "list_custom_fields", "get_custom_field",
                 "create_custom_field", "update_custom_field",
                 "list_integrations", "get_integration", "create_integration",
                 "delete_integration", "list_webhooks", "trigger_webhook",
                 "list_dashboards", "get_dashboard", "create_dashboard",
                 "update_dashboard"):
        assert name in registered_policies(), name

    # Configuration management requires more than viewer read access.
    assert get_policy("create_custom_field").action == "edit"
    assert get_policy("trigger_webhook").action == "edit"
    assert get_policy("trigger_webhook").project_source == "object"


@pytest.mark.asyncio
async def test_config_read_and_write_samples(db_session, seed_user):
    import mcp_server.tools.custom_fields  # noqa: F401
    import mcp_server.tools.dashboards  # noqa: F401
    from mcp_server.tool_policy import authorize_tool_call

    owner, member, project, _ = await _world(db_session)

    # Member can read dashboards list (collection) for their project scope.
    read = await authorize_tool_call(db_session, member, "list_dashboards", {})
    assert read.allowed is True

    # Configuration changes are reserved to the project owner role.
    from app.models.custom_field import CustomField

    field = CustomField(project_id=project.id, name="cf", field_key=f"cf_{uuid.uuid4().hex[:8]}", field_type="text")
    db_session.add(field)
    await db_session.flush()
    member_edit = await authorize_tool_call(
        db_session, member, "update_custom_field", {"field_id": str(field.id)}
    )
    assert member_edit.allowed is False  # plain member lacks settings.edit

    owner_edit = await authorize_tool_call(
        db_session, owner, "update_custom_field", {"field_id": str(field.id)}
    )
    assert owner_edit.allowed is True


# --- A30: personal data and knowledge domains ----------------------------------


def test_personal_domains_registered():
    import mcp_server.tools.filters  # noqa: F401
    import mcp_server.tools.notifications  # noqa: F401
    import mcp_server.tools.wiki  # noqa: F401
    from app.models.wiki import WikiSpace
    from mcp_server.tool_policy import get_policy, registered_policies

    for name in ("list_wiki_pages", "get_wiki_page", "list_saved_filters",
                 "get_saved_filter", "create_saved_filter", "delete_saved_filter",
                 "list_notifications", "update_notification_preferences"):
        assert name in registered_policies(), name
    # Wiki pages resolve through the space (page.space.project_id).
    assert get_policy("get_wiki_page").project_via == ("space",)
    assert get_policy("list_wiki_pages").model is WikiSpace


@pytest.mark.asyncio
async def test_notifications_are_private_to_the_caller(
    db_session, seed_user, seed_project, monkeypatch
):
    from contextlib import asynccontextmanager

    import mcp_server.tools.notifications as notifications_tool
    from mcp_server.session import set_current_user
    from mcp_server.tools.notifications import list_notifications

    # The tool opens its own session; bind it to this test's database instead
    # of relying on a migrated local file that a fresh clone does not have.
    @asynccontextmanager
    async def _session():
        yield db_session

    monkeypatch.setattr(notifications_tool, "get_db_session", _session)
    set_current_user(seed_user)
    result = await list_notifications(user_id=str(uuid.uuid4()))
    assert "错误" in result
    assert "自己的通知" in result

    own = await list_notifications(user_id=str(seed_user.id))
    assert '"total": 0' in own or '"total":0' in own


@pytest.mark.asyncio
async def test_saved_filters_scoped_to_owner(db_session, seed_user, seed_project, monkeypatch):
    from contextlib import asynccontextmanager

    from app.models.saved_filter import SavedFilter
    from mcp_server.session import set_current_user
    from mcp_server.tools import filters as filters_mod
    from mcp_server.tools.filters import get_saved_filter, list_saved_filters

    @asynccontextmanager
    async def _fake_session():
        yield db_session

    monkeypatch.setattr(filters_mod, "get_db_session", _fake_session)

    mine = SavedFilter(
        project_id=seed_project.id, name="mine", owner_id=seed_user.id,
        conditions="[]"
    )
    db_session.add(mine)
    await db_session.flush()

    other = User(
        username=f"f-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(other)
    await db_session.flush()

    set_current_user(seed_user)
    listed = await list_saved_filters()
    assert mine.name in listed

    # Another identity cannot read the filter by id.
    set_current_user(other)
    stolen = await get_saved_filter(str(mine.id))
    assert "自己的筛选器" in stolen


# --- A31: organization, reporting, and AI domains ------------------------------


def test_org_domains_registered_and_closure():
    """全部注册工具都有策略：无未登记即默认放行的入口。"""
    import mcp_server.tools  # noqa: F401  (imports every tool module)
    import mcp_server.tools.audit_logs  # noqa: F401
    import mcp_server.tools.portfolios  # noqa: F401
    import mcp_server.tools.reports  # noqa: F401
    import mcp_server.tools.teams  # noqa: F401
    from mcp_server.server import mcp
    from mcp_server.tool_policy import get_policy, registered_policies

    for name in ("list_portfolios", "get_portfolio", "create_portfolio",
                 "update_portfolio", "delete_portfolio", "list_teams",
                 "get_team", "create_team", "update_team", "delete_team",
                 "add_team_member", "remove_team_member", "list_audit_logs",
                 "export_sprint_report", "export_defect_report",
                 "ai_analyze_requirement", "ai_suggest_schedule",
                 "ai_detect_risks", "ai_estimate_effort",
                 "ai_generate_test_cases", "list_issues", "get_issue",
                 "create_issue", "update_issue", "delete_issue"):
        assert name in registered_policies(), name

    import asyncio

    tools = asyncio.run(mcp.list_tools())
    missing = [t.name for t in tools if get_policy(t.name) is None]
    assert missing == []


@pytest.mark.asyncio
async def test_regular_user_cannot_query_audit_logs(db_session, seed_user):
    import mcp_server.tools.audit_logs  # noqa: F401
    from mcp_server.session import set_current_user
    from mcp_server.tools.audit_logs import list_audit_logs

    set_current_user(seed_user)
    result = await list_audit_logs()
    assert "系统管理员" in result


@pytest.mark.asyncio
async def test_ai_tools_inherit_identity_without_project_grant(db_session, seed_user):
    """AI 工具只接自由文本：不凭参数获得任何项目授权。"""
    from mcp_server.tool_policy import authorize_tool_call

    import mcp_server.tools.ai  # noqa: F401

    verdict = await authorize_tool_call(
        db_session, seed_user, "ai_analyze_requirement", {"text": "需求描述"}
    )
    assert verdict.allowed is True
    # No project scope was granted by the call itself.
    assert verdict.authorized_project_ids is None
    verdict_project_arg = await authorize_tool_call(
        db_session,
        seed_user,
        "ai_analyze_requirement",
        {"text": "x", "project_id": str(uuid.uuid4())},
    )
    assert verdict_project_arg.allowed is True
    assert verdict_project_arg.authorized_project_ids is None
