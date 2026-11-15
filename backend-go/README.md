# RDTools Go backend (port in progress)

目标：用 Go 1:1 重写当前 Python 后端，最终不再依赖 Python 运行。

顺序与停止条件见 [ADR-0016](../docs/adr/0016-go-backend-rewrite-before-pilot.md)：Go 优先，团队试点等核心切片完成后再开始。
模块清单与切片排期草案见 [module-inventory](../docs/plans/2026-11-15-go-rewrite/module-inventory.md)。

## 当前状态

| 切片 | 内容 | 状态 |
|---|---|---|
| S1 认证 | `POST /api/v1/auth/login`、`GET /api/v1/auth/me`、`/healthz`、`/health/readiness`、`/health/version` | 与 Python 参考实现 9/9 一致 |
| S2 事项（读） | `GET /api/v1/work-items/`：项目/状态/类型/负责人/标签过滤、limit、管理员与成员可见性 | 6/6 一致（累计 15/15） |
| S3 事项读写与状态流转 | 创建、详情、更新、revision、审计行、编号计数器、状态流转与状态分类 | 未开始 |
| S4 搜索与 RQL | RQL 词法/语法/编译、分页排序、保存过滤器 | 未开始 |

## 等效性怎么验

`backend/scripts/parity/run_local.sh` 会：

1. 起一次性 PostgreSQL，用现有 Alembic 迁移建库（Go 暂时复用 Python 迁移产生的 schema）；
2. `seed.py` 写入固定用户、项目与两个事项（固定 UUID 与时间戳）；
3. 分别启动 Python 参考实现（18081）与 Go 候选（18082），端口占用时直接报错退出；
4. `run_parity.py` 回放语料，比较状态码、content-type 与 JSON 结构。

```bash
bash backend/scripts/parity/run_local.sh   # 期望：cases: 15, diffs: 0
```

## 约定

- `access_token` 每次不同，比较时归一化为占位符。
- 时间输出按 Python `datetime.isoformat()`：微秒非零才带 6 位小数。
- 标签过滤沿用 Python 语义：去空格、大小写不敏感、命中任一即返回。
- 可见性：管理员看全部；其他人看自己报告、所属项目或自己拥有的项目。
- Python 只作为 CI 参照实现；Go 端不 import、不调用任何 Python 代码。
- 差异先改 Go；若确认 Python 行为是缺陷，另行立项，不在移植里顺手改。

## 已知差距（尚未移植，语料未覆盖）

写路径（创建、更新、状态流转）、权限矩阵、审计副作用、通知与 watch、outbox、SSE、MCP 工具、worker/scheduler、AI 与交付模块。

## 目录

```
cmd/server        入口与优雅退出
internal/config   RDTOOLS_* 环境变量解析（含 __ 嵌套命名）
internal/security 密码哈希与 JWT
internal/store    PostgreSQL 查询
internal/api      HTTP 路由与响应序列化
```
