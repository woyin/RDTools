# JR-M08 实际改法记录：需求域并入事项（requirement-kind WorkItem）

> 本文件位于计划目录（用户保留文件，不提交）。记录三提交制的实际落地与各次偏差。

## 目标形态（任务卡）
Requirement 模型及其表退役；需求域由 `requirement_kind` 非空的 WorkItem 承载；
旧 id 经 legacy_id_map 兼容；分三提交：①结构+数据迁移 ②后端消费方切换 ③前端与接口下线。

## 提交1（94c0960）结构 + 数据迁移
- `LegacyIdMap` 模型（backend/app/models/legacy_id_map.py）：entity_type/legacy_id → work_item_id，唯一约束防重复映射。
- WorkItem 新列（迁移 20260928_0014_requirement_merge.py）：
  `requirement_kind`、`business_value`、`value_outcome`、`value_metric`、`stakeholder`（+ children 树沿用 parent_id）。
- 迁移逐行把 requirements 表迁为 requirement-kind WorkItem：
  * type="story"、requirement_kind=原 requirement_type、status 映射、number/key 经既有分配器；
  * legacy_id_map 写入 (entity_type='requirement', legacy_id=旧 id, work_item_id=新 id)；
  * 回填 test_cases / test_case_drafts / sprint_items 的 work_item_id（按原 requirement_id → legacy map）。
- requirements 表**留在库中**（0014 不删），供 0015 做全量断言后删除。

## 提交2（b08a41a）后端消费方切换
- 需求解析统一入口：`app/ai/entity_text.py::resolve_requirement_work_item_id(db, id)`——先按 WorkItem.id 直配（新 id 即 requirement-kind 事项 id），再查 legacy_id_map（旧 id 兼容）。
- requirements router 重写为 410 stub（include_in_schema=False，detail 提示「需求已并入事项：请改用 /api/v1/work-items（requirement_kind 非空即为需求）」），旧客户端可感知迁移而非静默 404。
- mcp_server/tools/requirements.py 5 个工具同样降级为迁移提示 stub。
- 各消费方改为查 requirement-kind WorkItem：analytics（requirement_total/covered/by_status）、traceability 矩阵（requirement_id 字段语义=事项 id）、value_maps（requirement_type 只看 requirement_kind 回退 tags）、search、testing（requirement_id 输入经 resolver 转 work_item_id）、comments polymorphic "requirement" 注册改 WorkItem。
- 顺带修两个产品缺陷：`app/ai_sdlc/service.py::apply_sdlc_plan` 的 WorkItem 构造漏传 parent_id；`app/ai_sdlc/router.py` adopt 响应同时记 created_wi_ids/created_req_ids。

## 提交3（本次）模型删除 + 接口下线 + 前端
- 删除 `app/models/requirement.py` 及全部关联：test_case/test_case_draft/sprint 的 requirement_id 列与 relationship、project.requirements relationship、models/__init__ 导出、`app/requirements/schemas.py`。
- issues.requirement_id **保留**（值不动）但去 ForeignKey——JR-M05 将经 legacy_id_map 转为 relates_to 关系。
- 迁移 20260928_0015_drop_requirements.py：
  * upgrade 先断言 requirements 全部行都在 legacy_id_map（LEFT JOIN 反查计数=0，否则 RuntimeError 拒绝删表）→ drop issues FK（PG 命名 FK 直接 drop；SQLite unnamed FK 用 batch naming_convention 定位）→ drop 三表 requirement_id 及其索引（先 inspect get_indexes，防 batch 重建时报 no such column）→ drop requirements 表。
  * downgrade 重建 requirements 表全 DDL+索引与三表 requirement_id 列+FK（仅 schema 形状，数据恢复超范围，重建表为空）。
  * SQLite 批处理坑：drop_column 前必须显式 drop 关联索引；Unnamed FK 必须 batch naming_convention（fk_%(table)s_%(column)s_%(referred)s）才能定位删除；否则 `alembic check` 检出 remove_fk / remove_index 漂移。
- 消费方收尾：testing/schemas（TestCaseCreate/Response、DraftResponse 删 requirement_id；GenerateRequest 保留 legacy 输入经 resolver 转换）、sprints schemas/router 删 requirement_id、mutating_service.create_test_case 经 resolver 解析。
- 前端：Requirements 页重写为 `<Navigate to="/work-items" replace />`（components.jsx/constants.ts 删除）；TestCases/Dashboard/ProjectDetail 的需求列表改走 workItemsApi + 客户端过滤 requirement_kind 非空（服务端过滤待 JR-U05 RQL）；TestCases 创建 payload requirement_id→work_item_id；client.ts 删 requirementsApi；相关 vitest mock 适配。
- generate:api-types 重新生成 schema.d.ts。
- grep 证明：`backend/app`（迁移脚本除外）无 Requirement ORM 模型引用。

## 偏差与自主决策
1. **requirements 410 而非直接 404**：保留路由形状返回 410 Gone（HTTP 语义正确），旧 MCP 工具同理返回提示文本。
2. **U05 前无服务端 requirement_kind 过滤**：work_items 列表暂无该查询参数，前端客户端过滤，U05 RQL 落地后切换。
3. **issues.requirement_id 留列去 FK**：JR-M05 转 relates_to 前保持数据可读。
4. **迁移 0013 顺带修 PG 兼容**（本提交内）：randomblob→Python 生成 id；裸 SQL uuid 按方言（PG 带连字符/SQLite hex）；布尔字面量改参数绑定 True/False。PG 套件全量验证。
5. **PG 迁移测试种子列**：work_items 需 type/status/priority/reporter_id（NOT NULL），fixture 按真实迁移链构造。

## 门禁（提交3时点）
- BE 全量 2902 passed / 110 skipped；PG 套件 103 passed；SQLite+PG 空库迁移链 upgrade→check→downgrade→upgrade 干净；
- FE：vitest 154 passed、eslint、tsc、build 全过；api-types 已再生成。
