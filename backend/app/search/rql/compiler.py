"""JR-U05: RQL compiler — AST → SQLAlchemy expression.

Rules enforced here (never in string form — every comparison is a
parameterized SQLAlchemy expression):

* the caller's visibility scope is always appended to the query, so a
  user can never widen a query (``OR``/``NOT`` included) into items they
  cannot see;
* literal values are bound parameters — quotes, semicolons, SQL
  comments and keywords are inert text;
* unsupported field/operator/function combinations raise
  :class:`RqlError` with the field's source position.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.selectable import Select

from app.models.component import Component, WorkItemComponent
from app.models.label import Label
from app.models.project import Project
from app.models.sprint import Sprint, SprintItem, SprintStatus
from app.models.team import ProjectMember
from app.models.user import User, UserRole
from app.models.workflow_status import WorkflowStatus
from app.models.work_item import WorkItem, WorkItemKeyAlias
from app.search.rql.errors import RqlError
from app.search.rql.fields import STATUS_CATEGORIES
from app.search.rql.parser import And, Comparison, Function, Not, Or, Query

# Fields compared with plain equality semantics (= != IN NOT IN IS [NOT] EMPTY).
_EQUALITY_FIELDS = frozenset(
    {
        "project",
        "key",
        "type",
        "status",
        "statusCategory",
        "priority",
        "assignee",
        "reporter",
        "labels",
        "component",
        "sprint",
        "parent",
        "epic",
        "resolution",
        "requirementKind",
    }
)
_NUMERIC_FIELDS = frozenset({"storyPoints"})
_DATETIME_FIELDS = frozenset({"created", "updated"})
_DATE_FIELDS = frozenset({"due"})
_TEXT_FIELD = "text"

_ORDER_COLUMNS = {
    "type": WorkItem.type,
    "status": WorkItem.status,
    "priority": WorkItem.priority,
    "resolution": WorkItem.resolution,
    "storyPoints": WorkItem.story_points,
    "requirementKind": WorkItem.requirement_kind,
    "created": WorkItem.created_at,
    "updated": WorkItem.updated_at,
    "due": WorkItem.due_date,
}

_ACTIVE_SPRINTS = (SprintStatus.planning.value, SprintStatus.active.value)


# --- visibility --------------------------------------------------------------


def visibility_condition(user: User) -> ColumnElement[bool] | None:
    """The visibility clause every RQL search is forced to carry.

    Admins see everything; anyone else sees items they reported plus items
    in projects they own or belong to (same rule as the work item list).
    """
    if user.role == UserRole.admin.value:
        return None
    member_projects = select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)
    owned_projects = select(Project.id).where(Project.owner_id == user.id)
    return or_(
        WorkItem.reporter_id == user.id,
        WorkItem.project_id.in_(member_projects),
        WorkItem.project_id.in_(owned_projects),
    )


# --- value helpers -----------------------------------------------------------


def _key_id_select(value: str):
    """Select ids of work items matching canonical key (``PROJ-5``) or any historical alias."""
    canonical = select(WorkItem.id).join(Project, WorkItem.project_id == Project.id).where(
        Project.key.concat("-").concat(cast(WorkItem.number, String)) == value
    )
    alias = select(WorkItemKeyAlias.work_item_id).where(WorkItemKeyAlias.key == value)
    return canonical.union(alias)


def _key_ids_subquery(value: str) -> ColumnElement[bool]:
    """Match a work item by canonical key (``PROJ-5``) or any historical alias."""
    return WorkItem.id.in_(_key_id_select(value))


def _sprint_ids_by_status(statuses: tuple[str, ...]) -> Select:
    return select(Sprint.id).where(Sprint.status.in_(statuses))


def _items_in_sprints(sprint_ids: Select) -> ColumnElement[bool]:
    return WorkItem.id.in_(
        select(SprintItem.work_item_id).where(SprintItem.sprint_id.in_(sprint_ids))
    )


def _resolve_datetime(value: str | float | Function, user: User, position: int) -> datetime:
    if isinstance(value, Function):
        resolved = _eval_date_function(value, user, position, as_date=False)
        if isinstance(resolved, datetime):
            return resolved
        return datetime.combine(resolved, datetime.min.time())
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            raise RqlError(f"无效的日期时间 {value!r}", position) from None
    raise RqlError("日期字段需要日期值", position)


def _eval_date_function(
    fn: Function, user: User, position: int, *, as_date: bool
) -> datetime | date:
    now = datetime.utcnow()
    if fn.name == "now":
        _require_no_args(fn, position)
        result = now
    elif fn.name == "startofday":
        days = 0
        if fn.args:
            arg = fn.args[0]
            if isinstance(arg, Function):
                raise RqlError("startOfDay 的参数需要是天数偏移", position)
            days = _parse_day_offset(arg, position)
        day = now.date() + timedelta(days=days)
        result = datetime(day.year, day.month, day.day)
    elif fn.name == "startofweek":
        _require_no_args(fn, position)
        day = now.date() - timedelta(days=now.weekday())
        result = datetime(day.year, day.month, day.day)
    else:
        raise RqlError(f"该字段不支持函数 {fn.name}", position)
    return result.date() if as_date else result


def _require_no_args(fn: Function, position: int) -> None:
    if fn.args:
        raise RqlError(f"函数 {fn.name} 不接受参数", position)


def _parse_day_offset(value: str | float, position: int) -> int:
    if isinstance(value, (int, float)):
        return int(value)
    text = value.strip().lower()
    if text.endswith("d"):
        text = text[:-1]
    try:
        return int(text)
    except ValueError:
        raise RqlError("startOfDay 参数形如 -7d", position) from None


def _user_id_subquery(username: str):
    """Scalar subquery resolving a username to ``users.id`` for IN lists."""
    return select(User.id).where(User.username == username).scalar_subquery()


# --- node compilation --------------------------------------------------------


def compile_rql(query: Query, user: User) -> Select[tuple[WorkItem]]:
    """Compile a parsed RQL query into a visible, ordered WorkItem select."""
    stmt = select(WorkItem)
    if query.where is not None:
        stmt = stmt.where(_compile_node(query.where, user))
    scope = visibility_condition(user)
    if scope is not None:
        # Enforced *after* the user's expression: NOT/OR cannot escape it.
        stmt = stmt.where(scope)
    for item in query.order:
        if item.field == "key":
            project_key = select(Project.key).where(Project.id == WorkItem.project_id).scalar_subquery()
            columns = (project_key, WorkItem.number)
            stmt = stmt.order_by(*(
                column.desc().nullslast() if item.desc else column.asc().nullslast()
                for column in columns
            ))
            continue
        column = _ORDER_COLUMNS.get(item.field)
        if column is None:
            raise RqlError(f"字段 {item.field} 不支持排序", item.position)
        stmt = stmt.order_by(column.desc() if item.desc else column.asc())
    if not query.order:
        stmt = stmt.order_by(WorkItem.created_at.desc())
    return stmt


def _compile_node(node, user: User) -> ColumnElement[bool]:
    if isinstance(node, And):
        from sqlalchemy import and_

        return and_(*(_compile_node(part, user) for part in node.parts))
    if isinstance(node, Or):
        return or_(*(_compile_node(part, user) for part in node.parts))
    if isinstance(node, Not):
        return ~_compile_node(node.part, user)
    if isinstance(node, Comparison):
        return _compile_comparison(node, user)
    raise RqlError("不支持的查询节点", getattr(node, "position", 0))


def _compile_comparison(cmp: Comparison, user: User) -> ColumnElement[bool]:
    field = cmp.field
    if field == _TEXT_FIELD:
        return _compile_text(cmp)
    if field in _NUMERIC_FIELDS:
        return _compile_numeric(cmp)
    if field in _DATETIME_FIELDS or field in _DATE_FIELDS:
        return _compile_datetime(cmp, user)
    if field in _EQUALITY_FIELDS:
        return _compile_equality(cmp, user)
    raise RqlError(f"未知字段 {field}", cmp.position)


def _compile_text(cmp: Comparison) -> ColumnElement[bool]:
    description = func.coalesce(WorkItem.description, "")
    if cmp.op == "~":
        pattern = _like_pattern(cmp.values[0], cmp.position)
        return or_(WorkItem.title.ilike(pattern), description.ilike(pattern))
    if cmp.op == "!~":
        pattern = _like_pattern(cmp.values[0], cmp.position)
        return ~(or_(WorkItem.title.ilike(pattern), description.ilike(pattern)))
    raise RqlError("text 字段只支持 ~ 与 !~", cmp.position)


def _like_pattern(value: str | float | Function, position: int) -> str:
    if not isinstance(value, str):
        raise RqlError("text 匹配需要字符串", position)
    return f"%{value}%"


def _compile_numeric(cmp: Comparison) -> ColumnElement[bool]:
    column = WorkItem.story_points
    op = cmp.op
    if op == "is_empty":
        return column.is_(None)
    if op == "is_not_empty":
        return column.isnot(None)
    if op in ("in", "not_in"):
        values = [_as_number(v, cmp.position) for v in cmp.values]
        return column.in_(values) if op == "in" else ~column.in_(values)
    value = _as_number(cmp.values[0], cmp.position)
    return _apply_operator(column, op, value, cmp.position)


def _as_number(value: str | float | Function, position: int) -> float:
    if isinstance(value, Function):
        raise RqlError("数值字段不支持函数", position)
    try:
        return float(value)
    except (TypeError, ValueError):
        raise RqlError(f"无效的数值 {value!r}", position) from None


def _compile_datetime(cmp: Comparison, user: User) -> ColumnElement[bool]:
    as_date = cmp.field in _DATE_FIELDS
    column = WorkItem.due_date if as_date else (
        WorkItem.created_at if cmp.field == "created" else WorkItem.updated_at
    )

    def resolve(value):
        resolved = _resolve_datetime(value, user, cmp.position)
        return resolved.date() if as_date else resolved

    op = cmp.op
    if op == "is_empty":
        return column.is_(None)
    if op == "is_not_empty":
        return column.isnot(None)
    if op == "in":
        return column.in_([resolve(v) for v in cmp.values])
    if op == "not_in":
        return ~column.in_([resolve(v) for v in cmp.values])
    return _apply_operator(column, op, resolve(cmp.values[0]), cmp.position)


def _apply_operator(
    column, op: str, value, position: int
) -> ColumnElement[bool]:
    if op == "=":
        return column == value
    if op == "!=":
        return column != value
    if op == ">":
        return column > value
    if op == ">=":
        return column >= value
    if op == "<":
        return column < value
    if op == "<=":
        return column <= value
    raise RqlError(f"不支持的运算符 {op}", position)


def _compile_equality(cmp: Comparison, user: User) -> ColumnElement[bool]:
    """Compile an equality-style comparison for a non-datetime field."""
    if cmp.field in ("assignee", "reporter"):
        return _compile_user_field(cmp, user)
    field_compiler = _FIELD_COMPILERS.get(cmp.field)
    if field_compiler is not None:
        return field_compiler(cmp)
    if cmp.field == "status":
        return _compile_status(cmp)
    return _compile_enum_column(cmp)


def _compile_status(cmp: Comparison) -> ColumnElement[bool]:
    """Compile a status comparison against static values or workflow names."""
    op = cmp.op
    values = [_as_string(v, cmp.position) for v in cmp.values]
    names = select(WorkItem.id).join(
        WorkflowStatus,
        (WorkflowStatus.project_id == WorkItem.project_id)
        & (WorkflowStatus.key == WorkItem.status),
    ).where(WorkflowStatus.name.in_(values), WorkflowStatus.is_active.is_(True))
    condition = or_(WorkItem.status.in_(values), WorkItem.id.in_(names))
    if op in ("=", "in"):
        return condition
    if op in ("!=", "not_in"):
        return ~condition
    if op == "is_empty":
        return WorkItem.status.is_(None)
    if op == "is_not_empty":
        return WorkItem.status.isnot(None)
    raise RqlError("status 字段不支持该运算符", cmp.position)


def _compile_enum_column(cmp: Comparison) -> ColumnElement[bool]:
    """Compile a comparison against a single-valued work item column."""
    column = {
        "type": WorkItem.type,
        "priority": WorkItem.priority,
        "resolution": WorkItem.resolution,
        "requirementKind": WorkItem.requirement_kind,
    }[cmp.field]
    op = cmp.op
    if op == "is_empty":
        return column.is_(None)
    if op == "is_not_empty":
        return column.isnot(None)
    if op in ("in", "not_in"):
        values = [_as_string(v, cmp.position) for v in cmp.values]
        return column.in_(values) if op == "in" else ~column.in_(values)
    value = _as_string(cmp.values[0], cmp.position)
    return _apply_operator(column, op, value, cmp.position)


def _as_string(value: str | float | Function, position: int) -> str:
    if isinstance(value, Function):
        raise RqlError("该字段不支持函数", position)
    return str(value)


def _compile_labels(cmp: Comparison) -> ColumnElement[bool]:
    op = cmp.op
    names = [str(v).lower() for v in cmp.values if not isinstance(v, Function)]
    if len(names) != len(cmp.values):
        raise RqlError("labels 字段不支持函数", cmp.position)
    if op == "is_empty":
        return ~WorkItem.labels.any()
    if op == "is_not_empty":
        return WorkItem.labels.any()
    if op == "=":
        return WorkItem.labels.any(Label.name_lower == names[0])
    if op == "!=":
        return ~WorkItem.labels.any(Label.name_lower == names[0])
    if op == "in":
        return WorkItem.labels.any(Label.name_lower.in_(names))
    if op == "not_in":
        return ~WorkItem.labels.any(Label.name_lower.in_(names))
    raise RqlError("labels 字段不支持该运算符", cmp.position)


def _compile_sprint(cmp: Comparison) -> ColumnElement[bool]:
    op = cmp.op
    values = cmp.values
    if op == "is_empty":
        return ~_items_in_sprints(select(Sprint.id))
    if op == "is_not_empty":
        return _items_in_sprints(select(Sprint.id))
    if isinstance(values[0], Function):
        fn = values[0]
        if fn.name == "opensprints":
            _require_no_args(fn, cmp.position)
            condition = _items_in_sprints(_sprint_ids_by_status(_ACTIVE_SPRINTS))
        elif fn.name == "closedsprints":
            _require_no_args(fn, cmp.position)
            condition = _items_in_sprints(
                _sprint_ids_by_status((SprintStatus.completed.value, SprintStatus.cancelled.value))
            )
        else:
            raise RqlError(f"sprint 字段不支持函数 {fn.name}", fn.position)
        return condition if op in ("=", "in") else ~condition
    names = [_as_string(v, cmp.position) for v in values]
    sprint_ids = select(Sprint.id).where(Sprint.name.in_(names))
    condition = _items_in_sprints(sprint_ids)
    return condition if op in ("=", "in") else ~condition


def _compile_key(cmp: Comparison) -> ColumnElement[bool]:
    op = cmp.op
    values = [_as_string(v, cmp.position) for v in cmp.values]
    if op in ("=", "in"):
        return or_(*(_key_ids_subquery(v) for v in values))
    if op in ("!=", "not_in"):
        return ~(or_(*(_key_ids_subquery(v) for v in values)))
    if op == "is_empty":
        raise RqlError("key 字段恒非空，不支持 IS EMPTY", cmp.position)
    if op == "is_not_empty":
        raise RqlError("key 字段恒非空，不支持 IS NOT EMPTY", cmp.position)
    raise RqlError("key 字段不支持该运算符", cmp.position)


def _compile_parent(cmp: Comparison) -> ColumnElement[bool]:
    op = cmp.op
    if op == "is_empty":
        return WorkItem.parent_id.is_(None)
    if op == "is_not_empty":
        return WorkItem.parent_id.isnot(None)
    values = [_as_string(v, cmp.position) for v in cmp.values]
    condition = WorkItem.parent_id.in_(
        select(WorkItem.id).where(or_(*(WorkItem.id.in_(_key_id_select(v)) for v in values)))
    )
    return condition if op in ("=", "in") else ~condition


def _compile_epic(cmp: Comparison) -> ColumnElement[bool]:
    op = cmp.op
    epic_ids = select(WorkItem.id).where(WorkItem.type == "epic")
    if op == "is_empty":
        return or_(WorkItem.parent_id.is_(None), ~WorkItem.parent_id.in_(epic_ids))
    if op == "is_not_empty":
        return WorkItem.parent_id.in_(epic_ids)
    values = [_as_string(v, cmp.position) for v in cmp.values]
    matched_epics = select(WorkItem.id).where(
        WorkItem.type == "epic",
        or_(*(WorkItem.id.in_(_key_id_select(v)) for v in values)),
    )
    condition = WorkItem.parent_id.in_(matched_epics)
    return condition if op in ("=", "in") else ~condition


def _compile_user_field(cmp: Comparison, user: User) -> ColumnElement[bool]:
    column = WorkItem.owner_id if cmp.field == "assignee" else WorkItem.reporter_id
    op = cmp.op
    if op == "is_empty":
        return column.is_(None)
    if op == "is_not_empty":
        return column.isnot(None)
    resolved: list = []
    for value in cmp.values:
        if isinstance(value, Function):
            if value.name != "currentuser":
                raise RqlError(f"{cmp.field} 字段不支持函数 {value.name}", value.position)
            _require_no_args(value, cmp.position)
            resolved.append(user.id)
        else:
            text = _as_string(value, cmp.position)
            try:
                resolved.append(uuid.UUID(text))
            except ValueError:
                resolved.append(_user_id_subquery(text))
    if op in ("=", "in"):
        return column.in_(resolved)
    if op in ("!=", "not_in"):
        return ~column.in_(resolved)
    raise RqlError(f"{cmp.field} 字段不支持该运算符", cmp.position)


def _compile_project(cmp: Comparison) -> ColumnElement[bool]:
    op = cmp.op
    values = [_as_string(v, cmp.position) for v in cmp.values]
    project_ids = select(Project.id).where(Project.key.in_(values))
    if op in ("=", "in"):
        return WorkItem.project_id.in_(project_ids)
    if op in ("!=", "not_in"):
        return ~WorkItem.project_id.in_(project_ids)
    if op == "is_empty":
        return WorkItem.project_id.is_(None)
    if op == "is_not_empty":
        return WorkItem.project_id.isnot(None)
    raise RqlError("project 字段不支持该运算符", cmp.position)


def _compile_component(cmp: Comparison) -> ColumnElement[bool]:
    op = cmp.op
    values = [_as_string(v, cmp.position) for v in cmp.values]
    component_items = select(WorkItemComponent.work_item_id).join(
        Component, WorkItemComponent.component_id == Component.id
    )
    if op == "is_empty":
        return ~WorkItem.id.in_(select(WorkItemComponent.work_item_id))
    if op == "is_not_empty":
        return WorkItem.id.in_(select(WorkItemComponent.work_item_id))
    matched = component_items.where(Component.name.in_(values))
    if op in ("=", "in"):
        return WorkItem.id.in_(matched)
    if op in ("!=", "not_in"):
        return ~WorkItem.id.in_(matched)
    raise RqlError("component 字段不支持该运算符", cmp.position)


def _compile_status_category(cmp: Comparison) -> ColumnElement[bool]:
    op = cmp.op
    categories = [str(v).lower() for v in cmp.values if not isinstance(v, Function)]
    if len(categories) != len(cmp.values):
        raise RqlError("statusCategory 字段不支持函数", cmp.position)
    allowed_categories = {"todo", "in_progress", "done"}
    unknown = [c for c in categories if c not in allowed_categories]
    if unknown:
        raise RqlError(f"未知状态类别 {unknown[0]}", cmp.position)
    static_statuses = {
        status for category in categories for status in STATUS_CATEGORIES.get(category, ())
    }
    dynamic_statuses = select(WorkflowStatus.key).where(
        WorkflowStatus.project_id == WorkItem.project_id,
        WorkflowStatus.category.in_(categories),
        WorkflowStatus.is_active.is_(True),
    )
    condition = or_(WorkItem.status.in_(static_statuses), WorkItem.status.in_(dynamic_statuses))
    if op in ("=", "in"):
        return condition
    if op in ("!=", "not_in"):
        return ~condition
    raise RqlError("statusCategory 字段不支持该运算符", cmp.position)


# Field-specific equality compilers, dispatched by comparison field name.
_FIELD_COMPILERS: dict[str, Callable[[Comparison], ColumnElement[bool]]] = {
    "labels": _compile_labels,
    "sprint": _compile_sprint,
    "key": _compile_key,
    "parent": _compile_parent,
    "epic": _compile_epic,
    "project": _compile_project,
    "component": _compile_component,
    "statusCategory": _compile_status_category,
}
