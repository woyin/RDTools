# RQL — RDTools Query Language

RQL 是事项（Work Item）查询语言，用于 `POST /api/v1/search/work-items`。语法上接近 JQL 的常用子集：由 `backend-go/internal/rql` 手写递归下降解析器解析为 AST，再编译为参数化 PostgreSQL SQL 条件（无未参数化用户输入拼接）。任何用户查询都会被强制附加"用户可见项目"范围条件，`OR`/`NOT` 均无法逃逸。

## 端点

- `POST /api/v1/search/work-items`，请求体 `{"rql": "...", "page": 1, "page_size": 25}`，返回 `{rql, total, page, page_size, items}`（items 为事项响应对象，含迭代摘要）。
- `GET /api/v1/search/rql/suggest?q=前缀[&field=字段]`：不带 `field` 时补全字段名；带 `field` 时补全该字段的建议值（枚举字段给静态枚举，用户/迭代/日期/文本字段额外给函数名）。

## 语法

```
query      := or_expr [ORDER BY order_item ("," order_item)*]
or_expr    := and_expr ("OR" and_expr)*
and_expr   := not_expr ("AND" not_expr)*
not_expr   := "NOT" not_expr | primary
primary    := "(" or_expr ")" | comparison
comparison := field "IS" ["NOT"] "EMPTY"
            | field ["NOT"] "IN" "(" value ("," value)* ")"
            | field ["NOT"] "IN" set_function
            | field op value
op         := "=" | "!=" | "~" | "!~" | ">" | ">=" | "<" | "<="
order_item := field ["ASC" | "DESC"]
value      := 裸词 | '单引号字符串' | "双引号字符串" | 数字 | 函数
```

- 关键字（`AND OR NOT IN IS EMPTY ORDER BY ASC DESC`）大小写不敏感；关键字作值必须加引号。
- 字符串支持单引号或双引号，内部**无转义序列**（引号不可出现在同类引号内；这是刻意的注入面收窄）。
- 多个同级 `AND`/`OR` 平铺为一个节点；优先级 `NOT` > `AND` > `OR`。
- 错误以 `400` 返回，detail 为 `{"message": "...", "position": <0 起始的字符偏移>}`。

## 字段

| 字段 | 类型 | 支持的运算符 |
| --- | --- | --- |
| `project` | 项目 key | `= != IN NOT IN IS EMPTY IS NOT EMPTY` |
| `key` | 事项 key（规范 key 或历史别名） | `= != IN NOT IN`（恒非空，不支持 `IS [NOT] EMPTY`） |
| `type` `status` `priority` `resolution` `requirementKind` | 枚举 | 同 equality 组 |
| `statusCategory` | `todo` / `in_progress` / `done` | 同 equality 组 |
| `assignee` `reporter` | 用户（UUID、用户名或 `currentUser()`） | 同 equality 组 |
| `labels` | 标签名（多值，命中任一） | 同 equality 组 |
| `component` | 组件名 | 同 equality 组 |
| `sprint` | 迭代名或集合函数 | 同 equality 组 |
| `parent` | 事项 key | 同 equality 组（父事项的 key） |
| `epic` | 事项 key | 同 equality 组（父为 epic 且其 key 匹配） |
| `storyPoints` | 数值 | `= != > >= < <= IN NOT IN IS EMPTY IS NOT EMPTY` |
| `created` `updated` | 日期时间 | `= != > >= < <= IN NOT IN` |
| `due` | 日期 | 同上 |
| `text` | 标题+描述全文 | 仅 `~ !~`（大小写不敏感，空描述按空串处理） |

说明：`fixVersion` 暂未提供（模型无对应列），使用会报"未知字段"。

## 函数

- `currentUser()` — 当前登录用户（仅 `assignee` / `reporter`）。
- `openSprints()` / `closedSprints()` — `closedSprints()` 含 `completed` 与 `cancelled`；仅 `sprint` 字段。
- `now()` / `startOfDay()` / `startOfDay(±Nd)` / `startOfWeek()` — 日期函数（`N` 为整数天数偏移）；用于 `created` / `updated` / `due`。

## 示例

```
status = done
statusCategory != done AND project = RD
text ~ "登录"                        # 标题或描述包含"登录"，大小写不敏感
labels IN (backend, frontend)
assignee = currentUser() AND sprint IN openSprints()
parent = "RD-12"
epic = "RD-4" AND storyPoints >= 3
created >= startOfDay(-7d) AND resolution IS EMPTY
NOT (type = bug OR status = done)
ORDER BY priority ASC, created DESC   # 无 ORDER BY 时默认 created DESC
status = "order"                      # 关键字作值需要引号
```

注入防护：词法层只接受受限字符集，`;`、`--`、`&&` 等直接报"无法识别的字符"；带引号的注入串（如 `" OR "1"="1`）在语法层报错或作为字面值参与匹配，永远不会改变查询结构。

## 权限语义

查询结果 = 用户表达式 ∧ 用户可见范围（admin 可见全部；否则本人为报告人、或所属项目成员、或项目 owner 的项目内事项）。可见范围条件在编译期强制附加于用户表达式之后，因此任何 `OR` / `NOT` 组合都无法让无权项目的事项出现在结果中，`key` / `parent` / `epic` 等间接引用同样受此约束。

事项编号可使用 `ORDER BY key ASC` 或 `DESC`；按项目 key、项目内数字序号排序，无编号事项排最后。
