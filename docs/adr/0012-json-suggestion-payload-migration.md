# 以 JSON 作为 AI 排期建议载荷的规范

`AIScheduleSuggestion` 的 `suggestion` 字段统一以 JSON 载荷作为规范，新增迁移将历史 TEXT 列转换为 JSON，而不修改已发布的迁移。迁移先校验历史值；遇到非法 JSON 时整次迁移失败并报告记录，避免静默包装或丢失业务语义，同时保留可逆降级路径。这样与模型和调用方的结构化字典契约一致，并让 SQLite 与 PostgreSQL 的 schema 检查收敛。

## Considered Options

- 新增迁移并严格校验后转换为 JSON（采用）：保留结构化契约，非法数据显式阻断发布。
- 修改历史迁移：会改变已部署数据库的迁移语义，无法安全回放。
- 继续使用 TEXT 并在应用层自行序列化：数据库 schema 与领域契约继续分裂，`alembic check` 仍无法作为有效保护。
