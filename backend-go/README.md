# RDTools Go backend (port in progress)

目标：用 Go 1:1 重写当前 Python 后端，最终不再依赖 Python 运行。

## 当前状态

| 切片 | 内容 | 状态 |
|---|---|---|
| S1 认证 | `POST /api/v1/auth/login`、`GET /api/v1/auth/me`、`/healthz`、`/health/readiness`、`/health/version` | 已实现，与 Python 参考实现 9/9 请求无差异 |
| S2 事项 | 列表、创建、详情、权限矩阵 | 未开始 |
| S3 搜索 | RQL 解析与查询 | 未开始 |

## 等效性怎么验

`backend/scripts/parity/run_local.sh` 会：

1. 起一个一次性 PostgreSQL，用现有 Alembic 迁移建库（Go 暂时复用 Python 迁移产生的 schema）；
2. 用 `seed.py` 写入固定管理员；
3. 分别启动 Python 参考实现（18081）与 Go 候选（18082）；
4. 用 `run_parity.py` 回放语料，比较状态码、content-type 与 JSON 结构。

```bash
bash backend/scripts/parity/run_local.sh
```

输出示例：`cases: 9, diffs: 0`。

## 约定

- `access_token` 这类每次不同的值在比较时归一化为占位符。
- 时间比较：Go 侧按 Python `datetime.isoformat()` 的格式输出（微秒非零时才带小数）。
- Python 版本只作为 CI 参照实现；Go 端不 import、不调用任何 Python 代码。
- 差异必须先改 Go，除非能证明 Python 行为是缺陷；那样的改动要单独立项。

## 目录

```
cmd/server       入口与优雅退出
internal/config  RDTOOLS_* 环境变量解析（含 __ 嵌套命名）
internal/security 密码哈希与 JWT
internal/store    PostgreSQL 查询
internal/api      HTTP 路由与响应序列化
```
