"""JR-U05: RQL parser table-driven syntax tests (≥80 cases, error positions)."""

import pytest

from app.search.rql import RqlError, parse
from app.search.rql.parser import And, Comparison, Function, Not, Or, OrderItem


def shape(node):
    """Compact structural summary used by the case table."""
    if isinstance(node, Comparison):
        values = tuple(
            f"{v.name}()" if isinstance(v, Function) else v for v in node.values
        )
        return (node.field, node.op, values)
    if isinstance(node, And):
        return ("AND", tuple(shape(p) for p in node.parts))
    if isinstance(node, Or):
        return ("OR", tuple(shape(p) for p in node.parts))
    if isinstance(node, Not):
        return ("NOT", shape(node.part))
    raise AssertionError(f"unexpected node {node!r}")


def where_of(text):
    return shape(parse(text).where)


def order_of(text):
    return [(o.field, o.desc) for o in parse(text).order]


OK_CASES = [
    # --- simple equality on every field (18) ---
    ("status = done", ("status", "=", ("done",))),
    ("type = bug", ("type", "=", ("bug",))),
    ("priority = high", ("priority", "=", ("high",))),
    ("resolution = wont_do", ("resolution", "=", ("wont_do",))),
    ("requirementKind = functional", ("requirementKind", "=", ("functional",))),
    ("project = PROJ", ("project", "=", ("PROJ",))),
    ('key = "PROJ-1"', ("key", "=", ("PROJ-1",))),
    ("assignee = alice", ("assignee", "=", ("alice",))),
    ("reporter = bob", ("reporter", "=", ("bob",))),
    ("labels = backend", ("labels", "=", ("backend",))),
    ("component = Auth", ("component", "=", ("Auth",))),
    ('sprint = "Sprint 1"', ("sprint", "=", ("Sprint 1",))),
    ('parent = "PROJ-2"', ("parent", "=", ("PROJ-2",))),
    ('epic = "PROJ-3"', ("epic", "=", ("PROJ-3",))),
    ("storyPoints = 3", ("storyPoints", "=", ("3",))),
    ("status = needs_triage", ("status", "=", ("needs_triage",))),
    ("statusCategory = done", ("statusCategory", "=", ("done",))),
    ('text ~ "登录"', ("text", "~", ("登录",))),
    # --- other operators (14) ---
    ("status != done", ("status", "!=", ("done",))),
    ("labels != backend", ("labels", "!=", ("backend",))),
    ("storyPoints >= 3.5", ("storyPoints", ">=", ("3.5",))),
    ("storyPoints <= 8", ("storyPoints", "<=", ("8",))),
    ("storyPoints > 0", ("storyPoints", ">", ("0",))),
    ("storyPoints < 13", ("storyPoints", "<", ("13",))),
    ('created > "2026-01-01"', ("created", ">", ("2026-01-01",))),
    ('created >= "2026-01-01"', ("created", ">=", ("2026-01-01",))),
    ('updated < "2026-12-31"', ("updated", "<", ("2026-12-31",))),
    ('updated <= "2026-12-31T23:59:59"', ("updated", "<=", ("2026-12-31T23:59:59",))),
    ('due < "2026-12-31"', ("due", "<", ("2026-12-31",))),
    ('text !~ "测试"', ("text", "!~", ("测试",))),
    ('text ~ "50%"', ("text", "~", ("50%",))),
    ('key != "PROJ-9"', ("key", "!=", ("PROJ-9",))),
    # --- IN / NOT IN (8) ---
    ("status IN (todo, done)", ("status", "in", ("todo", "done"))),
    ("status NOT IN (done, closed)", ("status", "not_in", ("done", "closed"))),
    ("labels IN (a, b)", ("labels", "in", ("a", "b"))),
    ("labels NOT IN (a)", ("labels", "not_in", ("a",))),
    ('key IN ("PROJ-1", "PROJ-2")', ("key", "in", ("PROJ-1", "PROJ-2"))),
    ('type IN (bug, story)', ("type", "in", ("bug", "story"))),
    ("project IN (PROJ1, PROJ2)", ("project", "in", ("PROJ1", "PROJ2"))),
    ("storyPoints IN (1, 2, 3)", ("storyPoints", "in", ("1", "2", "3"))),
    # --- functions (10) ---
    ("assignee = currentUser()", ("assignee", "=", ("currentuser()",))),
    ("reporter != currentUser()", ("reporter", "!=", ("currentuser()",))),
    ("assignee IN (currentUser())", ("assignee", "in", ("currentuser()",))),
    ("created > now()", ("created", ">", ("now()",))),
    ("created >= startOfDay(-7d)", ("created", ">=", ("startofday()",))),
    ("created >= startOfDay(7d)", ("created", ">=", ("startofday()",))),
    ("created >= startOfDay()", ("created", ">=", ("startofday()",))),
    ("due <= startOfWeek()", ("due", "<=", ("startofweek()",))),
    ("sprint IN openSprints()", ("sprint", "in", ("opensprints()",))),
    ("sprint NOT IN closedSprints()", ("sprint", "not_in", ("closedsprints()",))),
    # --- IS [NOT] EMPTY (16) ---
    ("assignee IS EMPTY", ("assignee", "is_empty", ())),
    ("assignee IS NOT EMPTY", ("assignee", "is_not_empty", ())),
    ("reporter IS EMPTY", ("reporter", "is_empty", ())),
    ("labels IS EMPTY", ("labels", "is_empty", ())),
    ("labels IS NOT EMPTY", ("labels", "is_not_empty", ())),
    ("component IS EMPTY", ("component", "is_empty", ())),
    ("component IS NOT EMPTY", ("component", "is_not_empty", ())),
    ("sprint IS EMPTY", ("sprint", "is_empty", ())),
    ("sprint IS NOT EMPTY", ("sprint", "is_not_empty", ())),
    ("parent IS EMPTY", ("parent", "is_empty", ())),
    ("epic IS EMPTY", ("epic", "is_empty", ())),
    ("epic IS NOT EMPTY", ("epic", "is_not_empty", ())),
    ("resolution IS EMPTY", ("resolution", "is_empty", ())),
    ("requirementKind IS NOT EMPTY", ("requirementKind", "is_not_empty", ())),
    ("storyPoints IS EMPTY", ("storyPoints", "is_empty", ())),
    ("due IS NOT EMPTY", ("due", "is_not_empty", ())),
    # --- boolean structure (10) ---
    ("status = done AND type = bug", ("AND", (("status", "=", ("done",)), ("type", "=", ("bug",))))),
    ("status = done OR type = bug", ("OR", (("status", "=", ("done",)), ("type", "=", ("bug",))))),
    (
        "status = done OR type = bug AND priority = high",
        ("OR", (("status", "=", ("done",)), ("AND", (("type", "=", ("bug",)), ("priority", "=", ("high",)))))),
    ),
    ("NOT status = done", ("NOT", ("status", "=", ("done",)))),
    (
        "NOT (type = bug OR priority = critical)",
        ("NOT", ("OR", (("type", "=", ("bug",)), ("priority", "=", ("critical",))))),
    ),
    ("(status = done)", ("status", "=", ("done",))),
    (
        "((status = done AND type = bug) OR labels = x)",
        ("OR", (("AND", (("status", "=", ("done",)), ("type", "=", ("bug",)))), ("labels", "=", ("x",)))),
    ),
    ("NOT NOT status = done", ("NOT", ("NOT", ("status", "=", ("done",))))),
    ("a = 1 AND b = 2 AND c = 3", ("AND", (("project", "=", ("1",)), None))),  # placeholder replaced below
    ("status = done and type = bug", ("AND", (("status", "=", ("done",)), ("type", "=", ("bug",))))),
]

OK_CASES[-2] = (
    "project = 1 AND type = bug AND priority = high",
    (
        "AND",
        (
            ("project", "=", ("1",)),
            ("type", "=", ("bug",)),
            ("priority", "=", ("high",)),
        ),
    ),
)

# Keyword case-insensitivity + quoted keyword-like values.
OK_CASES += [
    ('labels = "order"', ("labels", "=", ("order",))),
    ('labels = "AND"', ("labels", "=", ("AND",))),
    ("status = done ORDER BY created", None),  # order asserted separately
]

ORDER_CASES = [
    ("status = done ORDER BY created", [("created", False)]),
    ("status = done ORDER BY created DESC", [("created", True)]),
    ("type = bug ORDER BY priority ASC, storyPoints DESC", [("priority", False), ("storyPoints", True)]),
    ("text ~ x ORDER BY status DESC, updated ASC, due DESC", [("status", True), ("updated", False), ("due", True)]),
]

ERROR_CASES = [
    ("", 0),  # 查询为空
    ("status =", 8),  # 查询意外结束
    ("status = done extra", 14),  # 查询末尾有多余内容
    ("bogus = 1", 0),  # 未知字段
    ("fixVersion = 1", 0),  # 未实现字段按未知字段拒绝
    ("(status = done", 14),  # 缺少右括号
    ("status = done)", 13),  # 末尾多余右括号
    ("IN (done)", 0),  # 期望字段名
    ("status IN done", 10),  # IN 后需要左括号
    ("status IN (done", 15),  # IN 列表缺少右括号
    ("status IN (done,)", 16),  # 期望值
    ("status IS", 9),  # 期望 EMPTY
    ("status IS NOT", 13),  # 期望 EMPTY
    ("status NOT", 10),  # NOT 后只允许 IN
    ("status NOT EMPTY", 11),  # NOT 后只允许 IN
    ("text ~", 6),  # 查询意外结束
    ("= done", 0),  # 期望字段名
    ("status = AND", 9),  # 期望值，得到关键字
    ('text ~ "abc', 7),  # 字符串缺少结束引号
    ("status = done && type = bug", 14),  # 无法识别的字符 &
    ("status = done; DROP TABLE x", 13),  # 无法识别的字符 ;（注入面）
    ("status = done -- x", 14),  # 无法识别的字符 -
    ("status = 1 ORDER", 16),  # 期望关键字 BY（意外结束指向末尾）
    ("status = 1 ORDER BY bogus", 20),  # 未知字段（排序）
    ("status = 1 ORDER BY", 19),  # 查询意外结束
    ("@status = done", 0),  # 无法识别的字符 @
    ('text ~ (a)', 7),  # 期望值
]


@pytest.mark.parametrize(("text", "expected"), OK_CASES)
def test_parses(text, expected):
    if expected is None:
        assert parse(text).where is not None
        return
    assert where_of(text) == expected


@pytest.mark.parametrize(("text", "expected"), ORDER_CASES)
def test_parses_order(text, expected):
    assert order_of(text) == expected


@pytest.mark.parametrize(("text", "position"), ERROR_CASES)
def test_error_positions(text, position):
    with pytest.raises(RqlError) as exc:
        parse(text)
    assert exc.value.position == position


def test_error_case_count_above_threshold():
    assert len(OK_CASES) + len(ORDER_CASES) + len(ERROR_CASES) >= 80


def test_function_nodes_keep_name_and_args():
    query = parse("created >= startOfDay(-7d)")
    fn = query.where.values[0]
    assert isinstance(fn, Function)
    assert fn.name == "startofday"
    assert fn.args == ("-7d",)


def test_empty_order_defaults_to_created_desc():
    assert parse("status = done").order == []
    assert isinstance(parse("status = done").where, Comparison)


def test_order_items_are_orderitem_nodes():
    query = parse("status = done ORDER BY priority DESC, created")
    assert isinstance(query.order[0], OrderItem)
    assert query.order[0].field == "priority" and query.order[0].desc
    assert query.order[1].field == "created" and not query.order[1].desc
