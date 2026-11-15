# RDTools Go backend (port in progress)

目标：用 Go 1:1 重写当前 Python 后端，最终不再依赖 Python 运行。

顺序与停止条件见 [ADR-0016](../docs/adr/0016-go-backend-rewrite-before-pilot.md)：Go 优先，团队试点等核心切片完成后再开始。
模块清单与切片排期草案见 [module-inventory](../docs/plans/2026-11-15-go-rewrite/module-inventory.md)。

## 当前状态

| 切片 | 内容 | 状态 |
|---|---|---|
| S1 认证 | `POST /api/v1/auth/login`、`GET /api/v1/auth/me`、`/healthz`、`/health/readiness`、`/health/version` | 与 Python 参考实现 9/9 一致 |
| S2 事项（读） | `GET /api/v1/work-items/`：项目/状态/类型/负责人/标签过滤、limit、管理员与成员可见性 | 6/6 一致（累计 15/15） |
| S3 事项读写与状态流转 | `POST /work-items/`、`GET /work-items/{id}`、`PUT /work-items/{id}`、`PATCH /work-items/{id}/status`、`GET /work-items/{id}/transitions`：校验、revision 乐观锁、项目编号计数、审计行、状态分类与流转规则 | 写路径 37/37 一致（累计 52/52） |
| S4 搜索与 RQL | RQL 词法/语法/编译、分页排序、保存过滤器 | 未开始 |

## 等效性怎么验

`backend/scripts/parity/run_local.sh` 会：

1. 起一次性 PostgreSQL，用现有 Alembic 迁移建库（Go 暂时复用 Python 迁移产生的 schema）；
2. `seed.py` 写入固定用户（管理员、项目只读成员、非成员）、项目与三个事项（固定 UUID 与时间戳）；
3. 分别启动 Python 参考实现（18081）与 Go 候选（18082），端口占用时直接报错退出；
4. `run_parity.py` 回放两组语料，比较状态码、content-type 与 JSON 结构；写路径语料另用 `reset_sql` 在每一侧运行前重置状态，并用 `db_readback` 读回数据库核对审计行、编号计数器与 resolution。

```bash
bash backend/scripts/parity/run_local.sh   # 期望：auth 15 + workitems_write 37，两组都 diffs: 0
```

## 约定

- `access_token` 每次不同，比较时归一化为占位符。
- 时间输出按 Python `datetime.isoformat()`：微秒非零才带 6 位小数。
- 标签过滤沿用 Python 语义：去空格、大小写不敏感、命中任一即返回。
- 可见性：管理员看全部；其他人看自己报告、所属项目或自己拥有的项目。
- Python 只作为 CI 参照实现；Go 端不 import、不调用任何 Python 代码。
- 差异先改 Go；若确认 Python 行为是缺陷，另行立项，不在移植里顺手改。
- 写路径用例逐侧重置：`reset_sql` 在请求前重置行、计数器与审计，`db_readback` 用 `{json.id}` 等占位符按本侧响应读回；`created_at`/`updated_at`/`id` 每侧不同，按 `ignore` 排除。
- 编号并发唯一由数据库保证：`UPDATE projects … RETURNING` 串行化 + `(project_id, number)` 唯一约束；语料只覆盖顺序分配，不覆盖真实并发。

## 已知差距（尚未移植，语料未覆盖）

S3 已实现创建/详情/字段更新/状态流转/可流转查询与审计行。以下仍未移植：

- 写路径附带副作用：watch 订阅、站内通知、提及、项目流事件（SSE）、自动化入队、标签关联（`labels`）、sprint 附加信息。
- 写入校验：portfolio/team/milestone/parent 关联一致性、负责人资格、epic/story/subtask 类型层级；跨项目迁移（`PUT` 携带 `project_id`）在 S3 直接拒绝。
- 其余 `work-items` 端点：`ai-drafts`、`bulk`、`board`、`by-key`、`import`、`intake`、`links`、`rank`、`specs`、`tree`、code-agent 运行。
- 其他未移植模块：权限矩阵细则、通知与 watch、outbox、MCP 工具、worker/scheduler、AI 与交付模块。

## 目录

```
cmd/server        入口与优雅退出
internal/config   RDTOOLS_* 环境变量解析（含 __ 嵌套命名）
internal/security 密码哈希与 JWT
internal/store    PostgreSQL 查询
internal/api      HTTP 路由与响应序列化
```
