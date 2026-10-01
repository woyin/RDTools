# RDTools 企业级对标 — 全子项目设计

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

> 日期: 2026-05-20
> 状态: Draft
> 前置文档: [2026-05-01-rdtools-productization-design.md](2026-05-01-rdtools-productization-design.md)
> 子项目序列: SP1(本文档) → SP2(AI赋能) → SP3(报表) → SP4(集成) → SP5(治理)

## 目标

将 RDTools 从"基本可用"提升到"对标 JIRA/禅道的企业级水准"，同时在所有关键环节嵌入 AI 赋能能力，形成差异化竞争力。

**范围约束:** 目标用户仍为 ≤20 人小团队，纯云部署，AI 辅助 + 人类决策模式。

## 整体路线图

| 子项目 | 核心主题 | 依赖 |
|--------|---------|------|
| SP1 | 工作项体验升级 | 无 |
| SP2 | AI 全面赋能 | SP1 |
| SP3 | 数据分析与报表 | SP1, SP2 |
| SP4 | 第三方集成 | SP1 |
| SP5 | 协作与治理增强 | SP1 |

SP4 和 SP5 可并行，无相互依赖。

---
---

# SP1: 工作项体验升级

---

## SP1 模块一: 自定义字段引擎

### 问题

工作项的字段结构（title, description, type, priority, status, assignee）是硬编码的。不同团队需要不同的字段（如"紧急程度""影响模块""客户名称"），JIRA 通过自定义字段解决了这个问题。

### 数据模型

```python
class CustomField(BaseModelMixin, Base):
    __tablename__ = "custom_fields"

    id: Mapped[GUID]       # 主键 UUID
    project_id: Mapped[GUID]  # FK → Project
    name: Mapped[str]         # 显示名，如"紧急程度"
    field_key: Mapped[str]    # 唯一标识，如"urgency_level"
    field_type: Mapped[str]   # text | number | date | select | multi_select | user | url
    # user 类型: value_text 存储 User UUID，验证时检查用户是否为项目成员
    options: Mapped[dict | None]  # JSON, select/multi_select 的可选值
    required: Mapped[bool]    # 是否必填
    default_value: Mapped[str | None]
    description: Mapped[str | None]  # 字段说明
    sort_order: Mapped[int]   # 排序权重
    # created_at, updated_at 继承自 BaseModelMixin

    __table_args__ = (
        UniqueConstraint("project_id", "field_key", name="uq_custom_field_project_key"),
    )


class CustomFieldValue(BaseModelMixin, Base):
    __tablename__ = "custom_field_values"

    id: Mapped[GUID]
    work_item_id: Mapped[GUID]  # FK → WorkItem
    field_id: Mapped[GUID]      # FK → CustomField
    value_text: Mapped[str | None]     # text, select, url, user 类型
    value_number: Mapped[float | None] # number 类型
    value_date: Mapped[date | None]    # date 类型
    value_json: Mapped[dict | None]    # multi_select 类型

    __table_args__ = (
        UniqueConstraint("work_item_id", "field_id", name="uq_field_value_item_field"),
    )
```

### 设计决策

1. **EAV 模式:** 使用 Entity-Attribute-Value 存储字段值。小团队场景下数据量有限，EAV 的性能劣势可忽略。如未来需要高性能筛选，可迁移到 JSONB 列（PostgreSQL）。
2. **项目级字段定义:** 字段属于项目，同一项目所有工作项共享字段 schema。不设全局字段（避免跨项目复杂度）。
3. **字段类型:** 7 种类型覆盖 90% 场景——text, number, date, select, multi_select, user, url。
4. **field_key:** 机器可读标识，用于 API 和搜索，项目内唯一。

### API

```
POST   /api/v1/projects/{project_id}/custom-fields          创建字段
GET    /api/v1/projects/{project_id}/custom-fields          获取字段列表
GET    /api/v1/projects/{project_id}/custom-fields/{id}     获取字段详情
PUT    /api/v1/projects/{project_id}/custom-fields/{id}     更新字段
DELETE /api/v1/projects/{project_id}/custom-fields/{id}     删除字段（需确认无工作项使用中）
```

工作项 API 变更:
- `GET /api/v1/work-items` 返回结果包含 `custom_fields: {field_key: value, ...}`
- `POST /api/v1/work-items` 和 `PATCH /api/v1/work-items/{id}` 接受 `custom_fields` 参数
- 自定义字段验证在 service 层执行（必填检查、类型检查、选项检查）

---

## SP1 模块二: 高级搜索与筛选

### 问题

当前只有简单的字段筛选（按状态、类型、指派人），无法进行复杂条件组合（如"高优先级 + 我负责的 + 最近一周创建的"），也无法保存常用筛选条件。

### 设计方案

采用结构化筛选器而非查询语言。小团队用户不需要学习 JQL 语法，通过 UI 交互式构建查询条件。

### 数据模型

```python
class SavedFilter(BaseModelMixin, Base):
    __tablename__ = "saved_filters"

    id: Mapped[GUID]
    name: Mapped[str]           # 如"我的高优先级待办"
    owner_id: Mapped[GUID]      # FK → User
    project_id: Mapped[GUID | None]  # 可选，null 表示跨项目
    is_shared: Mapped[bool]     # 是否共享给团队
    conditions: Mapped[dict]    # JSON 查询条件
    sort: Mapped[dict | None]   # JSON 排序规则
    # created_at, updated_at
```

### 条件结构

```json
{
  "operator": "AND",
  "conditions": [
    {
      "field": "status",
      "op": "in",
      "value": ["in_progress", "needs_triage"]
    },
    {
      "field": "priority",
      "op": "gte",
      "value": "high"
    },
    {
      "field": "assignee_id",
      "op": "eq",
      "value": "current_user"
    },
    {
      "field": "custom:urgency_level",
      "op": "eq",
      "value": "critical"
    },
    {
      "field": "created_at",
      "op": "between",
      "value": ["2026-05-01", "2026-05-20"]
    }
  ]
}
```

**支持的操作符:** `eq`, `neq`, `in`, `not_in`, `gt`, `gte`, `lt`, `lte`, `between`, `contains`, `starts_with`, `is_empty`, `is_not_empty`

**特殊值:** `current_user`（当前用户）, `current_sprint`（当前冲刺）, `today`, `this_week`, `this_month`

**自定义字段查询:** 字段名前缀 `custom:` 标识，后端通过 JOIN `CustomFieldValue` 表查询。

### API

```
POST   /api/v1/work-items/search        执行搜索（接收条件 JSON）
POST   /api/v1/filters                  保存筛选器
GET    /api/v1/filters                  获取我的筛选器列表（含共享给我的）
GET    /api/v1/filters/{id}             获取筛选器详情
PUT    /api/v1/filters/{id}             更新筛选器
DELETE /api/v1/filters/{id}             删除筛选器
```

### 后端实现

`SearchService.build_query(conditions)` 将条件 JSON 动态转换为 SQLAlchemy 查询:
1. 遍历 conditions，按 field 映射到模型列或自定义字段
2. 根据 op 构建对应 filter 表达式
3. 自定义字段通过 JOIN `CustomFieldValue` + 按 `field_key` 过滤
4. 支持 AND/OR 嵌套（最深 2 层，避免过度复杂）
5. 分页 + 总数返回

### 前端交互

- 筛选器条逐行添加：每行选择字段 → 操作符 → 值
- 支持 AND/OR 分组切换
- 已保存的筛选器出现在侧边栏快速访问
- URL 参数同步：筛选条件编码到 URL，支持分享链接

---

## SP1 模块三: 拖拽看板视图

### 设计

工作项列表页新增"看板"视图切换（与列表视图并列）。

**列定义:** 默认按工作项状态分列（7 个状态 = 7 列），支持折叠不常用的列。

**卡片内容:**
- 标题（截断显示）
- 类型图标 + 优先级色标（左边框颜色）
- 指派人头像
- 子任务进度条（如有子任务）

**交互:**
- 拖拽卡片到不同列 → 触发 `PATCH /work-items/{id}` 更新状态
- 工作流约束生效：非法状态转换在前端禁用（列变灰）
- WIP 限制：项目设置中配置每列最大卡片数，存储在项目配置 JSON 中（`settings.kanban_wip_limits = {"in_progress": 5, ...}`），超限时列头变红
- 快速筛选栏：我的 / 全部 / 按指派人

**技术选型:** `@hello-pangea/dnd`（react-beautiful-dnd 的活跃分支，兼容 React 19）

---

## SP1 模块四: 甘特图/时间线视图

### 设计

工作项列表页新增"时间线"视图切换（与列表、看板并列）。

**数据源:** 工作项的 `start_date` 和 `due_date` 字段（需新增到 WorkItem 模型）。

**模型变更:**
```python
# WorkItem 模型新增字段
start_date: Mapped[date | None]   # 计划开始日期
due_date: Mapped[date | None]     # 截止日期
```

**展示:**
- 工作项渲染为横向条，长度 = due_date - start_date
- 颜色按工作项类型区分
- 依赖关系用箭头连接（基于 WorkItemLink 中的 "depends_on" 类型）
- 里程碑标记为菱形 ◆（使用 `decision_follow_up` 类型，不新增类型，保持 7 种工作项类型不变）
- 进度条：已完成的子任务占比

**交互:**
- 左右拖拽调整时间范围
- 点击条形打开工作项详情侧边栏
- 缩放：日/周/月视图切换

**技术选型:** `gantt-task-react` 或基于 SVG 自绘轻量方案。优先评估 gantt-task-react 的 React 19 兼容性，不兼容则自绘。

---

## SP1 模块五: 工时追踪

### 数据模型

```python
class TimeLog(BaseModelMixin, Base):
    __tablename__ = "time_logs"

    id: Mapped[GUID]
    work_item_id: Mapped[GUID]   # FK → WorkItem
    user_id: Mapped[GUID]        # FK → User
    hours: Mapped[float]         # 耗费小时数
    logged_date: Mapped[date]    # 记录日期
    description: Mapped[str | None]   # 做了什么
    activity_type: Mapped[str]   # development | testing | review | meeting | other
    # activity_type 枚举值定义在独立 ActivityType enum 中
    # created_at, updated_at
```

**WorkItem 模型新增字段:**
```python
original_estimate: Mapped[float | None]   # 原始估算（小时）
remaining_estimate: Mapped[float | None]   # 剩余估算（小时，可手动调整）
# time_spent 通过 SUM(TimeLog.hours) 动态计算
```

### 交互

- 工作项详情面板中显示工时进度条: 已用 / 估算
- "记录工时"按钮: 选择日期 + 小时数 + 活动类型 + 描述
- 个人工时汇总: 日/周视图，显示各工作项的时间分配

### AI 赋能点

创建工作项时，AI 基于历史类似工作项的工时数据建议估算值。用户可接受或修改。

### API

```
POST   /api/v1/work-items/{id}/time-logs       记录工时
GET    /api/v1/work-items/{id}/time-logs        获取工时记录列表
DELETE /api/v1/work-items/{id}/time-logs/{log_id}  删除工时记录
GET    /api/v1/users/me/time-summary            个人工时汇总（按日/周/月）
```

---

## SP1 模块六: 子任务层级

### 设计

在 WorkItem 模型上增加自引用外键:

```python
# WorkItem 模型新增字段
parent_id: Mapped[GUID | None]   # FK → WorkItem (自引用)
```

### 规则

1. **层级深度:** 最深 3 层 — 工作项 → 子任务 → 孙任务。在 service 层校验，创建时检查父项深度。
2. **继承:** 子任务继承父任务的 `project_id`。
3. **进度计算:** 父任务的进度 = 已完成子任务数 / 总子任务数（存入缓存字段 `completion_percentage`，子任务变更时更新）。
4. **状态独立:** 子任务状态变更不影响父任务状态。可通过自动化规则配置联动行为。

### API

```
GET    /api/v1/work-items/{id}/children         获取子任务列表
GET    /api/v1/work-items/{id}/tree              获取完整子任务树
```

创建/更新工作项时指定 `parent_id`。删除父任务时提示处理方式（级联删除 / 仅解除关联）。

### 前端

- 工作项列表中，子任务缩进显示（树形结构）
- 工作项详情面板中显示子任务列表和完成进度
- 快速添加子任务（内联表单，不离开详情页）

---

## SP1 模块七: 批量操作

### API

```
POST /api/v1/work-items/bulk
```

请求体:
```json
{
  "work_item_ids": ["uuid1", "uuid2", "uuid3"],
  "action": "update",
  "changes": {
    "status": "in_progress",
    "assignee_id": "uuid-user",
    "priority": "high"
  }
}
```

**支持的操作:**
- `update`: 批量修改字段值（状态、指派人、优先级、自定义字段等）
- `delete`: 批量删除（需额外确认）
- `move_to_sprint`: 批量移入冲刺（通过关联 SprintItem 实现）

**约束:**
- 单次最多 100 条
- 返回操作结果统计: `{"success": 3, "failed": 0, "errors": []}`
- 前端: 列表视图中勾选多个工作项后显示批量操作工具栏

---

## SP1 数据库迁移

新增表: `custom_fields`, `custom_field_values`, `saved_filters`, `time_logs`

WorkItem 表新增列: `parent_id`, `start_date`, `due_date`, `original_estimate`, `remaining_estimate`, `completion_percentage`

迁移文件: `alembic/versions/20260520_0003_sp1_work_item_upgrade.py`

---

## SP1 验收标准

SP1 完成后，以下场景应可端到端完成:

1. 项目管理员创建 3 个自定义字段（选择框、日期、文本），设置为必填
2. 创建工作项时填写自定义字段值，保存后可查看和修改
3. 使用高级筛选器组合 3 个条件（状态 + 指派人 + 自定义字段），保存为"我的筛选器"
4. 切换到看板视图，拖拽工作项卡片变更状态，验证工作流约束生效
5. 切换到时间线视图，查看工作项的甘特图，确认依赖关系箭头正确
6. 为工作项记录工时，查看工时进度条和工时汇总
7. 创建子任务，验证进度自动计算
8. 勾选多个工作项，批量修改指派人
9. 所有新功能有对应的后端测试，测试覆盖率 ≥ 80%
10. 前端页面在移动端（375px 宽度）下可正常使用（响应式）

---
---

# SP2: AI 全面赋能

---

## SP2 概述

在所有关键研发环节嵌入 AI 辅助能力，让 RDTools 成为"AI 原生"的研发管理工具。这是 RDTools 对标 JIRA/禅道的核心差异化优势——两者均缺乏深度 AI 集成。

**设计原则:** 所有 AI 输出为建议性质，人类确认后才生效。

**AI 赋能双轨模型:**

| 轨道 | 覆盖范围 | 模块 |
|------|---------|------|
| 需求链路 AI | 需求收集 → 分析 → 拆解 → 故事编写 → 测试 → 验收 | 模块 2-7 |
| 项目管理 AI | 排期、风险、预测、回顾、日报、依赖、估算 | 模块 8-14 |

---

## SP2 模块一: AI 引擎架构升级

### 问题

当前 AI 系统只支持 OpenAI 单一 Provider，不支持流式输出，缺乏上下文管理。

### 设计方案

#### 多模型支持

在现有 `AIProvider` 抽象基础上，扩展多 Provider 支持：

```python
# 已有 providers/
#   base.py          → AIProvider 抽象基类
#   openai_provider.py → OpenAI 实现
# 新增:
#   anthropic_provider.py → Claude 实现
#   local_provider.py     → 本地模型 (Ollama/vLLM) 实现
```

**Provider 选择策略:**
- 通过 `config.yaml` 的 `ai.provider` 配置选择（openai | anthropic | local）
- 支持按功能配置不同 Provider（如: 排期用 Claude，代码分析用本地模型）
- 配置结构:
```yaml
ai:
  default_provider: openai
  providers:
    openai:
      api_key: ${OPENAI_API_KEY}
      model: gpt-5.4
    anthropic:
      api_key: ${ANTHROPIC_API_KEY}
      model: claude-sonnet-4-6
    local:
      base_url: http://localhost:11434
      model: qwen3
  feature_overrides:
    time_estimation: anthropic  # 工时估算用 Claude
    code_analysis: local         # 代码分析用本地模型
```

#### 流式输出

长文本生成场景（日报、回顾报告、需求分析）使用 SSE 流式返回：

```
GET /api/v1/ai/stream  (SSE 端点)
```

后端使用 FastAPI 的 `StreamingResponse` + `async_generator`，前端使用 `EventSource` API 接收。

#### AI 上下文管理

每次 AI 调用自动注入项目上下文，提高建议质量：

```python
class AIContext:
    project_summary: str       # 项目概述（名称、描述、技术栈）
    team_size: int             # 团队规模
    recent_sprint_velocity: list[float]  # 近 3 个冲刺速度
    open_work_items_count: int # 当前开放工作项数
    recent_bugs_count: int     # 近 30 天缺陷数
    tech_stack: list[str]      # 技术栈标签
```

上下文从数据库实时查询构建，缓存 5 分钟。

---

## SP2 模块二: AI 辅助需求收集

### 问题

需求从多个渠道（客户反馈、会议纪要、邮件、即时通讯）以非结构化文本形式进入系统。人工整理费时且容易遗漏。

### 设计

在现有的工作项 Intake 机制基础上，扩展 AI 辅助的多源需求收集能力。

### 功能

#### 多源文本导入与结构化

- 用户粘贴非结构化文本（会议纪要、客户反馈、PRD 片段），AI 自动识别其中包含的独立需求点
- 每个识别出的需求点生成一条建议，包含: 标题、描述摘要、建议类型（需求/缺陷/改进）
- 用户可逐条确认、修改或忽略

#### 需求去重检测

- AI 比对新输入与已有工作项/需求的语义相似度
- 高相似度（>0.85）时提示"可能与已有需求重复"，附带链接
- 用户决定是否合并或创建新条目

#### 批量需求解析

```
POST /api/v1/ai/parse-requirements
```

请求体:
```json
{
  "raw_text": "会议纪要内容...",
  "project_id": "uuid",
  "source": "meeting" | "email" | "chat" | "document" | "other"
}
```

AI 输出:
```json
{
  "requirements": [
    {
      "title": "支持数据导出为 Excel",
      "description": "用户需要将报表数据导出为 Excel 格式",
      "suggested_type": "requirement",
      "priority_hint": "medium",
      "confidence": 0.92
    },
    {
      "title": "修复移动端登录页面布局错位",
      "description": "iOS Safari 上登录按钮被键盘遮挡",
      "suggested_type": "bug",
      "priority_hint": "high",
      "confidence": 0.88
    }
  ],
  "duplicates": [
    {
      "input_index": 0,
      "existing_item_id": "uuid-xxx",
      "existing_title": "报表导出功能",
      "similarity": 0.87
    }
  ]
}
```

#### 前端交互

- Intake 页面增加"批量导入"按钮，打开文本粘贴区
- AI 解析后显示候选列表，每条可勾选确认/修改/忽略
- 确认后批量创建工作项

---

## SP2 模块三: AI 需求分析

### 问题

需求描述常常存在模糊、矛盾、不完整等问题，在开发阶段才发现会导致返工。

### 功能

#### 需求完整性检查

AI 对需求文本进行多维度审查：

- **信息缺失检测:** 是否缺少验收标准？是否缺少非功能需求（性能、安全）？
- **模糊表述识别:** "尽快""友好""高效"等主观表述标记为需澄清
- **矛盾检测:** 需求内部逻辑是否自洽？是否与已有需求冲突？
- **边界条件提示:** 异常场景、错误处理、空状态等是否覆盖

#### 影响分析

AI 分析需求对现有系统的影响范围：

- 建议受影响的模块/功能区域
- 列出可能需要修改的现有工作项
- 评估技术复杂度

#### API

```
POST /api/v1/ai/analyze-requirement
```

请求体:
```json
{
  "requirement_id": "uuid",
  "analysis_types": ["completeness", "ambiguity", "conflict", "impact"]
}
```

AI 输出:
```json
{
  "completeness": {
    "score": 0.65,
    "missing": [
      "缺少性能要求（如响应时间阈值）",
      "缺少错误处理说明",
      "未定义用户角色"
    ]
  },
  "ambiguity": [
    {"text": "系统应快速响应", "reason": "快速是主观表述，建议量化为具体指标"},
    {"text": "支持主流浏览器", "reason": "需明确具体浏览器版本列表"}
  ],
  "conflicts": [
    {"with": "REQ-42: 用户必须登录才能访问", "reason": "本需求要求无需登录即可预览"}
  ],
  "impact": {
    "affected_areas": ["认证模块", "API 网关", "前端路由"],
    "complexity": "medium",
    "estimated_files_changed": "8-12"
  }
}
```

#### 前端交互

- 需求详情页增加"AI 分析"按钮
- 分析结果以标签形式显示在需求旁（缺失项标红、模糊项标黄、冲突项标橙）
- 每个问题可点击展开 AI 的修改建议

---

## SP2 模块四: AI 需求拆解

### 问题

大型需求（Epic）需要拆分为可独立交付的用户故事，人工拆解容易遗漏场景或拆分粒度不均匀。

### 功能

#### 智能拆解策略

AI 根据需求特征选择拆解策略：

| 需求特征 | 拆解策略 | 示例 |
|---------|---------|------|
| 多用户角色 | 按角色拆分 | 管理员视角 / 普通用户视角 |
| 多工作流 | 按操作拆分 | 创建 / 编辑 / 删除 / 查询 |
| 多平台 | 按平台拆分 | Web / 移动端 / API |
| 复杂业务规则 | 按规则拆分 | 正常流程 / 异常流程 / 边界条件 |

#### INVEST 校验

每个拆分出的故事自动进行 INVEST 原则校验：
- **I**ndependent: 是否独立可交付？
- **N**egotiable: 是否有讨论空间？
- **V**aluable: 是否对用户有明确价值？
- **E**stimable: 是否可估算？
- **S**mall: 粒度是否合适（建议 1-3 天）？
- **T**estable: 是否有明确的验收标准？

#### API

```
POST /api/v1/ai/decompose-requirement
```

请求体:
```json
{
  "requirement_id": "uuid",
  "strategy": "auto" | "by_role" | "by_workflow" | "by_platform" | "by_rule",
  "max_stories": 8,
  "target_size_days": 2
}
```

AI 输出:
```json
{
  "strategy_used": "by_workflow",
  "stories": [
    {
      "title": "用户可创建自定义字段",
      "description": "作为项目管理员，我希望可以为项目创建自定义字段，以便收集特定业务数据。",
      "acceptance_criteria": [
        "字段支持 7 种类型",
        "可设置必填/选填",
        "创建后立即在表单中显示"
      ],
      "invest_score": {
        "independent": true,
        "negotiable": true,
        "valuable": true,
        "estimable": true,
        "small": true,
        "testable": true,
        "overall": 0.92
      },
      "suggested_estimate_hours": 8
    }
  ],
  "warnings": [
    "故事 3 的粒度偏大（预估 5 天），建议进一步拆分"
  ]
}
```

#### 前端交互

- 需求详情页点击"AI 拆解"按钮
- 展示拆解结果卡片列表，每张卡片可展开查看验收标准和 INVEST 评分
- 用户可拖拽调整顺序、修改内容、拆分子项
- 确认后批量创建为子工作项（parent_id 指向原需求）

---

## SP2 模块五: AI 故事编写

### 问题

用户故事的质量直接影响开发和验收效率。编写规范的用户故事和验收标准需要经验和时间。

### 功能

#### 用户故事生成

从需求描述自动生成标准格式的用户故事：

```
作为 [角色]，我希望 [功能]，以便 [价值]。
```

#### 验收标准生成

为每个用户故事生成 Gherkin 格式的验收条件：

```gherkin
Given 项目中已配置自定义字段"紧急程度"
When 用户创建新工作项
Then 应显示"紧急程度"下拉选项
And 未填写时若该字段为必填，应显示错误提示
```

#### 故事模板建议

根据需求类型推荐故事模板：
- CRUD 类需求 → 标准 CRUD 故事模板（增删改查各一个故事）
- 流程类需求 → 状态机故事模板（每个状态转换一个故事）
- 报表类需求 → 数据+展示故事模板

#### API

```
POST /api/v1/ai/generate-stories
```

请求体:
```json
{
  "requirement_id": "uuid",
  "format": "user_story" | "job_story",
  "include_acceptance_criteria": true,
  "acceptance_format": "gherkin" | "checklist"
}
```

AI 输出:
```json
{
  "stories": [
    {
      "user_story": "作为项目管理员，我希望可以在项目设置中定义自定义字段，以便针对不同项目收集特定数据。",
      "acceptance_criteria": [
        {
          "gherkin": "Given 用户是项目管理员\nWhen 进入项目设置 > 自定义字段\nThen 显示字段列表页面，包含创建按钮",
          "narrative": "管理员可访问自定义字段配置页面"
        },
        {
          "gherkin": "Given 字段列表页面\nWhen 点击创建字段\nThen 弹出表单，可选择 7 种字段类型",
          "narrative": "支持创建 7 种类型的字段"
        }
      ],
      "edge_cases": [
        "字段 key 重名时的错误提示",
        "删除正在使用中的字段的确认流程",
        "字段数量上限（建议 50 个）"
      ]
    }
  ]
}
```

#### 前端交互

- 工作项创建/编辑页中点击"AI 生成故事"
- 侧边栏显示生成结果，可逐条接受到描述或验收标准字段
- 提供模板选择（用户故事 / Job Story）

---

## SP2 模块六: AI 测试辅助

### 问题

当前已有基础的 AI 测试用例生成（`generate_test_cases`），但缺少测试计划编排、测试优先级排序和测试覆盖率分析。

### 功能

#### 测试计划生成（增强）

基于需求拆解的用户故事，自动生成完整的测试计划：
- 每个用户故事对应一组测试用例
- 自动标注测试类型（功能测试 / 边界测试 / 异常测试 / 性能测试）
- 生成测试执行顺序建议（依赖关系、风险优先级）

#### 风险驱动测试优先级

AI 分析需求变更频率、历史缺陷分布、技术复杂度，建议测试优先级：
- 高风险区域: 建议增加测试用例密度
- 低风险区域: 建议简化测试覆盖

#### 测试覆盖率分析

- 需求-测试用例追踪矩阵自动生成
- 识别未被任何测试用例覆盖的验收条件
- 识别需求变更后需要更新的测试用例

#### API

```
POST /api/v1/ai/generate-test-plan
POST /api/v1/ai/analyze-test-coverage
```

**测试计划生成请求:**
```json
{
  "requirement_id": "uuid",
  "test_types": ["functional", "boundary", "error_handling", "performance"],
  "detail_level": "detailed" | "summary"
}
```

**测试计划生成输出:**
```json
{
  "test_plan": {
    "name": "自定义字段引擎测试计划",
    "total_cases": 24,
    "by_type": {
      "functional": 12,
      "boundary": 5,
      "error_handling": 5,
      "performance": 2
    },
    "execution_order": [
      {"group": "字段创建", "case_ids": ["tc1", "tc2", "tc3"], "reason": "基础功能，后续测试的前置条件"},
      {"group": "字段验证", "case_ids": ["tc4", "tc5"], "reason": "依赖字段创建成功"},
      {"group": "边界测试", "case_ids": ["tc6", "tc7", "tc8"], "reason": "验证创建后的边界条件"}
    ],
    "risk_areas": [
      {"area": "多选字段", "risk": "high", "reason": "JSON 序列化场景复杂"},
      {"area": "并发编辑", "risk": "medium", "reason": "多用户同时修改字段值"}
    ]
  }
}
```

**覆盖率分析请求:**
```json
{
  "requirement_id": "uuid",
  "test_case_ids": ["tc1", "tc2", ...]
}
```

**覆盖率分析输出:**
```json
{
  "coverage_percentage": 0.78,
  "covered_criteria": 14,
  "uncovered_criteria": [
    {"criterion": "删除正在使用中的字段应提示确认", "suggestion": "添加边界测试用例"},
    {"criterion": "字段值搜索支持自定义字段", "suggestion": "添加集成测试用例"}
  ],
  "outdated_cases": [
    {"case_id": "tc5", "reason": "关联的需求描述在 3 天前有变更"}
  ]
}
```

#### 前端交互

- 需求详情页显示"测试覆盖率"进度条
- 点击可查看未覆盖的验收条件和 AI 的用例建议
- 测试计划页面可一键生成 AI 建议的测试计划

---

## SP2 模块七: AI 验收辅助

### 问题

验收环节需要逐条核对验收条件，人工操作繁琐且容易遗漏。需求变更后验收标准同步困难。

### 功能

#### 验收检查单生成

基于用户故事的验收条件，自动生成交互式检查单。每个验收条件关联可验证的操作步骤。

#### 实现一致性分析

将实际实现（通过代码提交、状态变更、测试结果推断）与验收条件进行对比，识别差距。

#### 验收报告生成

汇总测试结果、验收条件检查状态、遗留问题，生成验收报告草稿。

#### API

```
POST /api/v1/ai/generate-acceptance-checklist
POST /api/v1/ai/verify-acceptance
POST /api/v1/ai/acceptance-report
```

**验收检查单请求:**
```json
{
  "work_item_id": "uuid",
  "include_test_results": true
}
```

**验收检查单输出:**
```json
{
  "checklist": [
    {
      "criterion": "管理员可访问自定义字段配置页面",
      "verifiable": true,
      "test_case_id": "tc1",
      "test_status": "passed",
      "status": "verified"
    },
    {
      "criterion": "支持创建 7 种类型的字段",
      "verifiable": true,
      "test_case_id": "tc2",
      "test_status": "passed",
      "status": "verified"
    },
    {
      "criterion": "删除使用中的字段应提示确认",
      "verifiable": true,
      "test_case_id": "tc8",
      "test_status": "failed",
      "status": "failed",
      "failure_detail": "删除时未弹出确认对话框，直接删除成功"
    }
  ],
  "summary": {
    "total": 8,
    "verified": 6,
    "failed": 1,
    "not_tested": 1,
    "completion_percentage": 0.75
  }
}
```

**验收报告请求:**
```json
{
  "work_item_id": "uuid",
  "include_test_results": true,
  "include_commits": true
}
```

**验收报告输出:**
```json
{
  "report": {
    "work_item": "自定义字段引擎",
    "acceptance_status": "conditional_pass",
    "summary": "8 项验收条件中 6 项通过，1 项失败，1 项未测试。建议修复 tc8 关联缺陷后重新验收。",
    "details": [...],
    "related_commits": 12,
    "test_pass_rate": 0.92,
    "recommendation": "有条件通过。建议修复字段删除确认缺陷后标记为完成。"
  }
}
```

#### 前端交互

- 工作项详情页显示验收进度（通过/失败/未测试）
- 点击"AI 验收检查"生成检查单，逐条勾选确认
- 验收完成后一键生成验收报告

---

## SP2 模块八: 智能排期建议

### 问题

手动排期依赖经验，容易忽略依赖关系和团队容量。属于项目管理 AI 轨道。

### 数据模型

```python
class AIScheduleSuggestion(BaseModelMixin, Base):
    __tablename__ = "ai_schedule_suggestions"

    id: Mapped[GUID]
    sprint_id: Mapped[GUID | None]    # 关联冲刺
    project_id: Mapped[GUID]          # 关联项目
    suggested_by: Mapped[GUID]        # FK → User（触发建议的人）
    suggestion: Mapped[dict]          # JSON 建议内容
    accepted: Mapped[bool | None]     # None=待定, True=接受, False=拒绝
    feedback: Mapped[str | None]      # 用户反馈
    # created_at, updated_at
```

### AI 输入

```json
{
  "work_items": [
    {"id": "uuid", "title": "...", "priority": "high", "estimate": 8, "dependencies": ["uuid2"]}
  ],
  "team_capacity": {
    "total_hours": 160,
    "members": [
      {"id": "uuid", "name": "张三", "available_hours": 40, "skills": ["backend"]}
    ]
  },
  "constraints": {
    "sprint_start": "2026-05-20",
    "sprint_end": "2026-06-02"
  }
}
```

### AI 输出

```json
{
  "plan": [
    {
      "work_item_id": "uuid1",
      "assignee": "张三",
      "start_date": "2026-05-20",
      "end_date": "2026-05-22",
      "confidence": 0.85
    }
  ],
  "warnings": [
    "工作项 X 和 Y 存在循环依赖",
    "张三本周容量已用 90%，建议分散任务"
  ],
  "risks": [
    {"item": "高优先级任务集中在第二周", "severity": "medium"}
  ]
}
```

### API

```
POST /api/v1/ai/suggest-schedule    生成排期建议
POST /api/v1/ai/schedule/{id}/accept  接受建议（自动创建 SprintItem）
POST /api/v1/ai/schedule/{id}/reject  拒绝建议（附反馈）
```

---

## SP2 模块九: 风险评估与预警

### 设计

系统自动监控项目健康指标，当检测到异常模式时生成风险预警。

### 数据模型

```python
class RiskAlert(BaseModelMixin, Base):
    __tablename__ = "risk_alerts"

    id: Mapped[GUID]
    project_id: Mapped[GUID]
    risk_type: Mapped[str]      # schedule | quality | scope | resource
    severity: Mapped[str]       # low | medium | high | critical
    title: Mapped[str]          # 如"冲刺进度落后 30%"
    description: Mapped[str]    # 详细描述
    evidence: Mapped[dict]      # JSON 数据证据
    suggested_action: Mapped[str | None]  # AI 建议的应对措施
    status: Mapped[str]         # active | acknowledged | resolved | dismissed
    acknowledged_by: Mapped[GUID | None]  # FK → User
    # created_at, updated_at
```

### 触发规则

系统定时（每小时）或事件触发时运行风险检测：

| 风险类型 | 检测条件 | 严重度 |
|---------|---------|--------|
| 进度风险 | 冲刺燃尽偏离理想线 > 20% | medium/high |
| 进度风险 | 工作项即将到期但未开始 | high |
| 质量风险 | 近 7 天缺陷率突增 > 50% | high |
| 质量风险 | 测试通过率 < 80% | medium |
| 范围风险 | 冲刺期间新增工作项 > 20% 容量 | medium |
| 资源风险 | 某成员工时负荷 > 120% | high |
| 依赖风险 | 阻塞型依赖未解除 | high |

### API

```
GET  /api/v1/projects/{id}/risks              获取项目风险列表
PATCH /api/v1/risks/{id}/acknowledge           确认风险
PATCH /api/v1/risks/{id}/dismiss               忽略风险
GET  /api/v1/projects/{id}/risk-dashboard      风险仪表盘数据
```

---

## SP2 模块十: 进度预测

### 设计

基于历史数据和当前状态，AI 预测工作项/冲刺的预计完成时间。

### API

```
POST /api/v1/ai/predict-completion
```

请求体:
```json
{
  "scope": "work_item" | "sprint" | "project",
  "target_id": "uuid",
  "factors": ["history", "current_velocity", "team_capacity"]
}
```

响应:
```json
{
  "predicted_completion_date": "2026-06-05",
  "confidence": 0.78,
  "analysis": {
    "current_progress": 0.45,
    "remaining_effort_hours": 32,
    "team_velocity_trend": "declining",
    "blocking_dependencies": 1,
    "key_factors": [
      "近 2 个冲刺速度呈下降趋势（-15%）",
      "1 个高优先级阻塞依赖"
    ]
  },
  "scenarios": {
    "optimistic": "2026-06-02",
    "realistic": "2026-06-05",
    "pessimistic": "2026-06-10"
  }
}
```

### 前端展示

- 冲刺详情页显示"预测完成"卡片（三场景日期 + 置信度）
- 工作项详情页显示预测完成日期标签
- 预测与实际对比（回顾时显示预测准确度）

---

## SP2 模块十一: AI 回顾分析

### 设计

冲刺结束时，AI 自动分析冲刺数据并生成回顾报告草稿。

### API

```
POST /api/v1/ai/retrospective
```

请求体:
```json
{
  "sprint_id": "uuid",
  "include_sections": ["velocity", "quality", "highlights", "improvements"]
}
```

AI 自动收集的数据:
- 冲刺速度（计划 vs 实际）
- 工作项完成率（按类型分布）
- 缺陷引入和修复趋势
- 工时分布（按活动类型）
- WIP 超限次数
- 风险事件统计

AI 输出:
```json
{
  "summary": "本次冲刺速度 42 点，较上冲刺提升 8%。但缺陷率升高 20%...",
  "highlights": [
    "完成了 3 个高优先级需求",
    "测试覆盖率从 65% 提升到 78%"
  ],
  "concerns": [
    "后半周缺陷激增，主要集中在前端模块",
    "WIP 超限 3 次，团队成员上下文切换过多"
  ],
  "improvements": [
    "建议前半周安排更多代码审查时间，减少后半周缺陷",
    "建议设置 WIP 限制为 3，减少并行任务"
  ],
  "metrics": {
    "planned_velocity": 40,
    "actual_velocity": 42,
    "carry_over": 2,
    "bugs_found": 8,
    "bugs_fixed": 6
  }
}
```

---

## SP2 模块十二: AI 日报/周报生成

### 设计

自动汇总用户的工作项变更、工时记录、评论活动，生成结构化日报/周报草稿。

### API

```
POST /api/v1/ai/daily-report
POST /api/v1/ai/weekly-report
```

请求体:
```json
{
  "user_id": "current_user",
  "date": "2026-05-20"           // 日报: 当天; 周报: 本周一
  "style": "concise" | "detailed"  // 简洁 / 详细
}
```

AI 自动收集的数据:
- 当日/周完成的工作项
- 记录的工时（按活动类型分组）
- 新增的评论和讨论
- 状态变更历史

AI 输出:
```json
{
  "report": "## 今日工作\n- 完成：自定义字段引擎后端开发（4h）\n- 进行中：高级搜索 API 集成测试（2h）\n- 明日计划：看板视图前端开发\n\n## 风险项\n- 搜索性能需在 1000+ 工作项场景下验证",
  "time_breakdown": {
    "development": 6,
    "testing": 2
  }
}
```

---

## SP2 模块十三: 依赖关系分析

### 设计

分析工作项之间的依赖关系图，识别关键路径和潜在阻塞。

### API

```
POST /api/v1/ai/analyze-dependencies
```

请求体:
```json
{
  "project_id": "uuid",
  "scope": "sprint" | "milestone" | "all",
  "scope_id": "uuid"
}
```

AI 输出:
```json
{
  "critical_path": ["uuid1", "uuid3", "uuid7"],
  "bottlenecks": [
    {"item_id": "uuid3", "reason": "被 4 个工作项依赖，但尚未开始"}
  ],
  "circular_dependencies": [],
  "suggestions": [
    "优先启动 uuid3，它是 4 个后续任务的前置条件",
    "uuid5 和 uuid6 无依赖，可并行执行"
  ]
}
```

### 前端展示

- 依赖关系图可视化（有向无环图，关键路径高亮）
- 集成在甘特图视图中（箭头连接 + 颜色编码）

---

## SP2 模块十四: AI 工时估算

### 设计

创建工作项时，AI 基于历史类似工作项的工时数据建议估算值。

### API

```
POST /api/v1/ai/estimate-effort
```

请求体:
```json
{
  "work_item": {
    "title": "实现用户权限管理模块",
    "description": "...",
    "type": "task",
    "priority": "high"
  },
  "context": {
    "project_id": "uuid"
  }
}
```

AI 输出:
```json
{
  "estimate_hours": 16,
  "confidence": 0.72,
  "similar_items": [
    {"title": "实现审批工作流", "actual_hours": 14, "similarity": 0.85},
    {"title": "实现通知模块", "actual_hours": 12, "similarity": 0.78}
  ],
  "breakdown": {
    "development": 10,
    "testing": 4,
    "review": 2
  }
}
```

### 触发时机

- 创建工作项时自动调用，估算值预填到 `original_estimate` 字段
- 用户可手动修改，系统不强制采用
- 定期重新估算未完成的工作项，比较实际 vs 预测偏差

---

## SP2 数据库迁移

新增表: `ai_schedule_suggestions`, `risk_alerts`

迁移文件: `alembic/versions/20260520_0004_sp2_ai_empowerment.py`

---

## SP2 验收标准

**需求链路 AI:**

1. 粘贴一段会议纪要，AI 正确识别出 3 个以上独立需求点，每条有合理的标题、类型和优先级建议
2. AI 检测到与已有需求的重复，提示"可能重复"并附带链接
3. 对一个需求执行 AI 分析，返回缺失信息、模糊表述和影响范围评估
4. AI 将一个 Epic 需求拆解为 3-6 个用户故事，每个故事包含验收标准和 INVEST 评分
5. AI 为用户故事生成 Gherkin 格式的验收条件，至少覆盖正常流程和 1 个边界条件
6. AI 生成测试计划，包含测试类型分布、执行顺序和风险区域标注
7. 查看需求的测试覆盖率，AI 标识出未覆盖的验收条件并建议补充用例
8. AI 生成验收检查单，与测试结果关联，标识通过/失败/未测试
9. AI 生成验收报告，包含通过率、遗留问题和通过建议

**项目管理 AI:**

10. 配置文件中可切换 AI Provider（openai/anthropic/local）
11. 长文本 AI 输出（日报、回顾、验收报告）支持流式显示
12. 在冲刺规划页面点击"AI 排期建议"，获取合理排期方案
13. 系统自动检测到进度落后时生成风险预警，可在风险面板中确认
14. 查看冲刺详情时显示进度预测（三场景日期 + 置信度）
15. 冲刺结束时生成回顾报告草稿，包含速度、质量、改进建议
16. 一键生成当日工作日报（基于工时和工作项变更）
17. 查看项目依赖关系图，关键路径高亮
18. 创建工作项时自动获得工时估算建议
19. 所有 AI 功能在 API 不可用时优雅降级，不影响核心功能

---
---

# SP3: 数据分析与报表

---

## SP3 概述

为研发团队提供决策所需的数据可视化能力，覆盖冲刺级别、项目级别和团队级别的多维分析。

---

## SP3 模块一: 冲刺报表

### 燃尽图 / 燃起图

**数据源:**
- 燃尽图: 冲刺内剩余工时（或工作项数）随时间变化
- 燃起图: 冲刺内已完成工时（或工作项数）随时间变化
- 理想线: 线性从总量到零

**计算逻辑:**
- 每日快照: 每日零时记录当前冲刺的剩余/完成工作项数（新增 `SprintSnapshot` 模型）
- 实际线: 基于快照数据绘制
- 理想线: 线性插值

```python
class SprintSnapshot(BaseModelMixin, Base):
    __tablename__ = "sprint_snapshots"

    id: Mapped[GUID]
    sprint_id: Mapped[GUID]       # FK → Sprint
    snapshot_date: Mapped[date]   # 快照日期
    total_items: Mapped[int]      # 总工作项数
    completed_items: Mapped[int]  # 已完成数
    total_points: Mapped[float | None]    # 总故事点
    completed_points: Mapped[float | None]  # 已完成故事点
    remaining_hours: Mapped[float | None]   # 剩余工时
    # created_at, updated_at

    __table_args__ = (
        UniqueConstraint("sprint_id", "snapshot_date", name="uq_sprint_snapshot_date"),
    )
```

### 速度图表

跨冲刺的故事点/工作项完成趋势。直接从 Sprint 数据聚合，无需额外存储。

### 累积流图

按天统计各状态的工作项数量，形成堆叠面积图。数据源同 `SprintSnapshot`。

### API

```
GET /api/v1/sprints/{id}/burndown     燃尽图数据
GET /api/v1/sprints/{id}/burnup       燃起图数据
GET /api/v1/projects/{id}/velocity    速度图表数据
GET /api/v1/sprints/{id}/cumulative-flow  累积流图数据
```

---

## SP3 模块二: 缺陷分析

### 数据模型

无需新表，从现有 Issue + WorkItem + TestRun 数据聚合。

### 分析维度

- **缺陷密度:** 缺陷数 / 工作项数（按模块/类型）
- **缺陷趋势:** 近 30 天每日新增/关闭缺陷数
- **缺陷分布:** 按严重程度、类型、模块的分布饼图
- **修复周期:** 从创建到关闭的平均时长
- **缺陷引入阶段:** 需求缺陷 / 设计缺陷 / 编码缺陷 / 测试遗漏

### API

```
GET /api/v1/projects/{id}/defect-density     缺陷密度
GET /api/v1/projects/{id}/defect-trend       缺陷趋势
GET /api/v1/projects/{id}/defect-distribution 缺陷分布
GET /api/v1/projects/{id}/defect-metrics     缺陷综合指标
```

---

## SP3 模块三: 自定义仪表盘

### 数据模型

```python
class Dashboard(BaseModelMixin, Base):
    __tablename__ = "dashboards"

    id: Mapped[GUID]
    name: Mapped[str]           # 如"项目总览"
    owner_id: Mapped[GUID]      # FK → User
    project_id: Mapped[GUID | None]  # 可选，null 为全局仪表盘
    is_shared: Mapped[bool]     # 是否共享
    layout: Mapped[dict]        # JSON 布局配置
    # created_at, updated_at


class DashboardWidget(BaseModelMixin, Base):
    __tablename__ = "dashboard_widgets"

    id: Mapped[GUID]
    dashboard_id: Mapped[GUID]  # FK → Dashboard
    widget_type: Mapped[str]    # chart_number | chart_line | chart_bar | chart_pie | chart_area | list_recent | chart_burndown | custom_query
    title: Mapped[str]          # 如"本周缺陷趋势"
    config: Mapped[dict]        # JSON Widget 配置（数据源、颜色、筛选条件等）
    position_x: Mapped[int]     # 网格位置 X
    position_y: Mapped[int]     # 网格位置 Y
    width: Mapped[int]          # 宽度（网格单位）
    height: Mapped[int]         # 高度（网格单位）
    # created_at, updated_at
```

### 预置 Widget 模板

| Widget 类型 | 描述 | 配置项 |
|------------|------|--------|
| chart_number | 数字卡片（如"开放缺陷数"） | 数据源查询、颜色、趋势线 |
| chart_line | 折线图 | 数据源、时间范围、分组维度 |
| chart_bar | 柱状图 | 数据源、分组维度、排序 |
| chart_pie | 饼图 | 数据源、分组维度 |
| chart_area | 面积图（累积流图等） | 数据源、堆叠方式 |
| list_recent | 最近工作项列表 | 筛选条件、显示字段、条数 |
| chart_burndown | 燃尽图 | 冲刺 ID |
| custom_query | 自定义查询结果 | SQL-like 条件 → 图表 |

### API

```
POST   /api/v1/dashboards                     创建仪表盘
GET    /api/v1/dashboards                     获取我的仪表盘列表
GET    /api/v1/dashboards/{id}                获取仪表盘详情（含 widgets）
PUT    /api/v1/dashboards/{id}                更新仪表盘
DELETE /api/v1/dashboards/{id}                删除仪表盘
POST   /api/v1/dashboards/{id}/widgets        添加 Widget
PUT    /api/v1/dashboards/{id}/widgets/{wid}  更新 Widget
DELETE /api/v1/dashboards/{id}/widgets/{wid}  删除 Widget
POST   /api/v1/dashboards/{id}/widgets/{wid}/data  获取 Widget 数据
```

### 前端

- 拖拽网格布局（react-grid-layout）
- Widget 数据自动刷新（可配置间隔，默认 5 分钟）
- 全屏模式（单个 Widget 放大查看）
- 预置"项目总览"仪表盘模板，新项目自动创建

---

## SP3 模块四: 报表导出

### PDF 导出

使用 WeasyPrint 将 HTML 报表渲染为 PDF。

```
POST /api/v1/reports/export/pdf
```

请求体:
```json
{
  "type": "sprint_report" | "defect_report" | "project_summary" | "dashboard",
  "target_id": "uuid",
  "options": {
    "date_range": ["2026-05-01", "2026-05-20"],
    "include_charts": true
  }
}
```

响应: PDF 文件流下载

### Excel 导出

使用 openpyxl 生成 Excel 文件。

```
POST /api/v1/reports/export/excel
```

支持导出:
- 工作项列表（含自定义字段）
- 工时汇总表
- 缺陷清单
- 测试执行记录

### AI 赋能点

- 自然语言查询: "上个月的 bug 趋势如何？" → AI 生成对应图表
- AI 数据解读: 对任意报表生成文字摘要和关键发现

---

## SP3 数据库迁移

新增表: `sprint_snapshots`, `dashboards`, `dashboard_widgets`

迁移文件: `alembic/versions/20260520_0005_sp3_analytics_reporting.py`

---

## SP3 验收标准

1. 查看冲刺燃尽图，实际线和理想线正确显示
2. 查看速度图表，显示近 6 个冲刺的速度趋势
3. 查看项目缺陷密度分析，按模块分组显示
4. 创建自定义仪表盘，添加 3 个 Widget（数字卡片、折线图、最近列表）
5. 拖拽调整 Widget 布局，保存后刷新页面布局不变
6. 导出冲刺报告为 PDF，包含图表
7. 导出工作项列表为 Excel，包含自定义字段
8. 每日快照自动生成（通过定时任务）
9. 所有图表有 loading 状态和错误状态处理
10. 图表支持暗色主题

---
---

# SP4: 第三方集成

---

## SP4 概述

建立统一的集成架构，连接 Git 平台、CI/CD 管道和即时通讯工具，让 RDTools 成为研发信息的中枢。

---

## SP4 模块一: 集成架构

### 设计

统一的事件总线 + Webhook 模式：

```
外部事件 → Webhook 接收器 → 事件标准化 → 规则引擎 → RDTools 内部动作
RDTools 事件 → 出站 Webhook → 外部系统通知
```

### 数据模型

```python
class Integration(BaseModelMixin, Base):
    __tablename__ = "integrations"

    id: Mapped[GUID]
    project_id: Mapped[GUID]        # FK → Project
    integration_type: Mapped[str]   # github | gitlab | jenkins | github_actions | feishu | dingtalk | slack | generic_webhook
    name: Mapped[str]               # 如"GitHub RDTools Repo"
    config: Mapped[dict]            # JSON 集成配置（URL、密钥、映射规则等）
    enabled: Mapped[bool]           # 是否启用
    last_sync_at: Mapped[datetime | None]  # 最后同步时间
    # created_at, updated_at


class IntegrationEvent(BaseModelMixin, Base):
    __tablename__ = "integration_events"

    id: Mapped[GUID]
    integration_id: Mapped[GUID]    # FK → Integration
    event_type: Mapped[str]         # push | pull_request | build | deployment | message
    external_id: Mapped[str]        # 外部系统的事件 ID
    payload: Mapped[dict]           # JSON 原始事件数据
    processed: Mapped[bool]         # 是否已处理
    result: Mapped[str | None]      # 处理结果描述
    # created_at, updated_at

    __table_args__ = (
        UniqueConstraint("integration_id", "external_id", name="uq_integration_event"),
    )
```

### Webhook 接收器

```
POST /api/v1/webhooks/{integration_id}/{token}
```

- 每个集成生成唯一 token 用于验证
- 接收后存入 `IntegrationEvent`，异步处理
- 支持重试（处理失败最多重试 3 次）

### API

```
POST   /api/v1/projects/{id}/integrations          创建集成
GET    /api/v1/projects/{id}/integrations          获取集成列表
GET    /api/v1/integrations/{id}                   获取集成详情
PUT    /api/v1/integrations/{id}                   更新集成配置
DELETE /api/v1/integrations/{id}                   删除集成
POST   /api/v1/integrations/{id}/test              测试连接
GET    /api/v1/integrations/{id}/events            获取事件日志
POST   /api/v1/integrations/{id}/sync              手动同步
```

---

## SP4 模块二: Git 平台集成

### GitHub 集成

**入站事件:**
- `push`: 解析 commit message 中的工作项编号（如 `RD-123`），关联到对应工作项，记录代码变更
- `pull_request`: PR 创建/更新/合并事件关联到工作项
- PR 合并时自动将关联工作项状态更新为"待验证"（可配置）

**出站事件:**
- 工作项状态变更时，在关联的 PR 上添加评论
- 工作项关闭时，自动在 commit 上打标签

**commit message 约定:**
```
feat(scope): 简短描述

RD-123 #comment 实现了自定义字段引擎
RD-124 #resolve 修复搜索性能问题
```

### GitLab 集成

与 GitHub 相同的事件映射逻辑，适配 GitLab Webhook 格式。

### 配置

```json
{
  "platform": "github",
  "repo_url": "https://github.com/org/repo",
  "webhook_secret": "...",
  "access_token": "...",
  "rules": {
    "auto_transition_on_merge": true,
    "merge_target_status": "needs_validation",
    "comment_on_pr": true,
    "work_item_pattern": "RD-(\\d+)"
  }
}
```

---

## SP4 模块三: CI/CD 集成

### 入站事件

- **构建开始:** 在关联工作项上显示"构建中"状态标签
- **构建成功:** 更新标签为"构建成功"
- **构建失败:** 自动创建缺陷工作项（可配置），包含构建日志链接
- **部署完成:** 更新工作项状态为"已部署"（可配置）

### GitHub Actions

通过 Workflow Webhook 触发。

### Jenkins

通过 Jenkins Notification Plugin 或 Webhook 触发。

### 配置

```json
{
  "platform": "github_actions",
  "rules": {
    "create_bug_on_failure": true,
    "bug_priority": "high",
    "auto_transition_on_deploy": true,
    "deploy_target_status": "done"
  }
}
```

---

## SP4 模块四: 即时通讯集成

### 飞书集成

**出站通知（RDTools → 飞书）:**
- 工作项分配/状态变更
- @提及
- 审批请求
- 风险预警
- 冲刺开始/结束

使用飞书机器人 Webhook 发送消息卡片。

**入站指令（飞书 → RDTools）:**
- `/bug <描述>` — 快速创建缺陷
- `/task <描述>` — 快速创建任务
- `/status <工作项编号>` — 查询状态
- `/my` — 查看我的待办

### 钉钉集成

与飞书相同的事件映射，适配钉钉机器人 Webhook 格式。

### Slack 集成

与飞书相同的事件映射，适配 Slack Incoming Webhook + Slash Commands。

### 配置

```json
{
  "platform": "feishu",
  "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/...",
  "notification_rules": [
    {"event": "work_item.assigned", "channels": ["dm"]},
    {"event": "risk_alert.critical", "channels": ["group"]}
  ],
  "bot_commands_enabled": true
}
```

---

## SP4 模块五: 通用出站 Webhook

### 设计

用户可配置自定义 Webhook，将 RDTools 事件推送到任意外部系统。

```python
class OutboundWebhook(BaseModelMixin, Base):
    __tablename__ = "outbound_webhooks"

    id: Mapped[GUID]
    project_id: Mapped[GUID]
    name: Mapped[str]            # 如"通知内部系统"
    url: Mapped[str]             # 目标 URL
    secret: Mapped[str | None]   # HMAC 签名密钥
    events: Mapped[list]         # JSON 订阅的事件类型列表
    headers: Mapped[dict | None] # JSON 自定义 HTTP 头
    enabled: Mapped[bool]
    # created_at, updated_at
```

### API

```
POST   /api/v1/projects/{id}/webhooks          创建出站 Webhook
GET    /api/v1/projects/{id}/webhooks          获取 Webhook 列表
PUT    /api/v1/webhooks/{id}                   更新 Webhook
DELETE /api/v1/webhooks/{id}                   删除 Webhook
POST   /api/v1/webhooks/{id}/test              发送测试事件
GET    /api/v1/webhooks/{id}/delivery-log      获取投递日志
```

---

## SP4 数据库迁移

新增表: `integrations`, `integration_events`, `outbound_webhooks`

迁移文件: `alembic/versions/20260520_0006_sp4_integrations.py`

---

## SP4 验收标准

1. 配置 GitHub 集成，push 事件自动关联到工作项（通过 commit message 中的编号）
2. PR 合并后关联工作项状态自动更新为"待验证"
3. CI 构建失败时自动创建缺陷工作项
4. 配置飞书集成，工作项分配时收到机器人消息通知
5. 在飞书中发送 `/bug 登录页面报错`，RDTools 中自动创建缺陷工作项
6. 创建通用出站 Webhook，工作项状态变更时收到 POST 请求
7. 集成事件日志可查看，失败的可以手动重试
8. 所有集成配置中的密钥字段加密存储
9. 集成不可用时（外部服务宕机）不影响 RDTools 核心功能

---
---

# SP5: 协作与治理增强

---

## SP5 概述

提升团队协作体验（编辑器、文件附件、通知）和安全治理能力（审计日志、SSO），满足企业级合规要求。

---

## SP5 模块一: 富文本编辑器

### 设计

替换当前的纯文本 `<textarea>`，支持 Markdown 编写和实时预览。

**技术选型:** Tiptap（基于 ProseMirror，可扩展性强，React 19 兼容）

**编辑器功能:**
- Markdown 快捷输入（输入 `#` 自动变标题，输入 `-` 自动变列表）
- 工具栏：加粗、斜体、标题、列表、代码块、链接、图片
- @提及：输入 `@` 弹出成员列表，选择后生成链接
- 代码块语法高亮
- 图片粘贴和上传
- 表格支持

**应用范围:**
- 工作项描述
- 评论
- Wiki 页面（当前已有独立编辑器，统一为 Tiptap）
- 需求描述

**存储格式:** Markdown（在数据库中存 Markdown 文本，前端实时渲染为 HTML）

---

## SP5 模块二: @提及通知

### 设计

在评论和描述中输入 `@` 触发成员选择器，选择后：
1. 存储为 `[@用户名](user:uuid)` 格式
2. 自动创建 Notification 记录，推送给被提及的用户
3. 被提及用户在通知中心看到带上下文的提醒

### 数据变更

现有 `Notification` 模型新增 `mention_context` 字段：
```python
# Notification 模型新增字段
mention_context: Mapped[str | None]   # "@张三 在工作项 XXX 中提到了你"
related_entity_type: Mapped[str | None]  # "work_item" | "comment" | "wiki"
related_entity_id: Mapped[GUID | None]   # 关联实体 ID
```

---

## SP5 模块三: 文件附件

### 数据模型

```python
class Attachment(BaseModelMixin, Base):
    __tablename__ = "attachments"

    id: Mapped[GUID]
    entity_type: Mapped[str]     # work_item | comment | wiki_page | requirement
    entity_id: Mapped[GUID]      # 关联实体 ID
    uploaded_by: Mapped[GUID]    # FK → User
    filename: Mapped[str]        # 原始文件名
    content_type: Mapped[str]    # MIME 类型
    file_size: Mapped[int]       # 字节数
    storage_path: Mapped[str]    # 存储路径（本地）或 S3 Key
    # created_at, updated_at
```

### 存储策略

通过配置选择存储后端：

```yaml
storage:
  backend: local | s3
  local:
    base_path: ./uploads
  s3:
    bucket: rdtools-uploads
    region: us-east-1
    prefix: attachments/
  limits:
    max_file_size_mb: 25
    allowed_types:
      - image/*
      - application/pdf
      - text/*
      - application/zip
      - application/vnd.openxmlformats-officedocument.*
```

### API

```
POST   /api/v1/attachments/upload               上传文件（multipart/form-data）
GET    /api/v1/attachments/{id}                  获取附件信息
GET    /api/v1/attachments/{id}/download         下载文件
DELETE /api/v1/attachments/{id}                  删除附件
GET    /api/v1/{entity_type}/{entity_id}/attachments  获取实体的附件列表
```

### 前端

- 拖拽上传区域
- 粘贴图片自动上传
- 附件列表显示：文件名、大小、上传者、上传时间
- 图片附件在描述/评论中内联显示

---

## SP5 模块四: 通知规则自定义

### 数据模型

```python
class NotificationPreference(BaseModelMixin, Base):
    __tablename__ = "notification_preferences"

    id: Mapped[GUID]
    user_id: Mapped[GUID]        # FK → User
    event_type: Mapped[str]      # work_item.assigned | work_item.status_changed | comment.created | risk_alert | approval.requested | ...
    channels: Mapped[dict]       # JSON {"in_app": true, "email": false, "webhook": true}
    project_id: Mapped[GUID | None]  # null = 全局规则
    enabled: Mapped[bool]
    # created_at, updated_at
```

### 默认规则

| 事件类型 | 默认渠道 |
|---------|---------|
| 工作项分配给我 | in_app + email |
| 我的工作项状态变更 | in_app |
| 有人 @提及我 | in_app + email |
| 我的审批请求 | in_app + email |
| 风险预警（高/严重） | in_app + email |
| 评论回复 | in_app |

### API

```
GET    /api/v1/users/me/notification-preferences   获取我的通知偏好
PUT    /api/v1/users/me/notification-preferences   更新通知偏好
POST   /api/v1/users/me/notification-preferences   创建自定义规则
DELETE /api/v1/users/me/notification-preferences/{id}  删除自定义规则
```

---

## SP5 模块五: 审计日志

### 数据模型

```python
class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[GUID]             # 主键
    user_id: Mapped[GUID | None] # FK → User（系统操作为 null）
    action: Mapped[str]          # create | update | delete | status_change | permission_change | login | logout
    entity_type: Mapped[str]     # work_item | project | user | permission | integration | ...
    entity_id: Mapped[GUID | None]
    changes: Mapped[dict | None] # JSON 变更详情 {"before": {...}, "after": {...}}
    ip_address: Mapped[str | None]
    user_agent: Mapped[str | None]
    created_at: Mapped[datetime]  # 仅 created_at，不可修改

    # 审计日志不继承 BaseModelMixin（无 updated_at，不可修改）
```

### 设计决策

1. **仅追加:** 审计日志只能 INSERT，不支持 UPDATE/DELETE。在 service 层强制执行。
2. **关键操作覆盖:** 创建/修改/删除实体、状态变更、权限变更、登录/登出、集成配置变更。
3. **变更详情:** `changes` 字段记录 before/after 快照（仅记录变更的字段，不全量快照）。
4. **保留策略:** 默认保留 90 天，可通过配置调整。

### API

```
GET /api/v1/admin/audit-logs          获取审计日志（管理员）
```

查询参数: `user_id`, `action`, `entity_type`, `date_from`, `date_to`, `page`, `page_size`

---

## SP5 模块六: SSO/OAuth 集成

### 设计

#### Microsoft OAuth（补全现有 placeholder）

当前 `backend/app/routers/auth.py` 已有 Microsoft OAuth 的 URL 生成，但缺少回调实现。

**补全内容:**
- `GET /api/v1/auth/microsoft/callback` — 处理 Microsoft 回调
- 交换 authorization code 获取 access token
- 获取用户 profile（email, name, avatar）
- 匹配现有用户（by email）或自动创建新用户
- 颁发 JWT token

#### GitHub OAuth

新增 GitHub OAuth 支持，流程与 Microsoft 相同。

#### 通用 OIDC

支持通过标准 OIDC 协议接入企业 IdP（如 Okta、Auth0、Keycloak）。

### 配置

```yaml
auth:
  oauth:
    microsoft:
      client_id: ${MS_CLIENT_ID}
      client_secret: ${MS_CLIENT_SECRET}
      tenant_id: common
    github:
      client_id: ${GITHUB_CLIENT_ID}
      client_secret: ${GITHUB_CLIENT_SECRET}
    oidc:
      issuer_url: https://auth.example.com
      client_id: ${OIDC_CLIENT_ID}
      client_secret: ${OIDC_CLIENT_SECRET}
```

### API

```
GET  /api/v1/auth/microsoft/login      发起 Microsoft OAuth
GET  /api/v1/auth/microsoft/callback   Microsoft 回调
GET  /api/v1/auth/github/login         发起 GitHub OAuth
GET  /api/v1/auth/github/callback      GitHub 回调
GET  /api/v1/auth/oidc/login           发起 OIDC 登录
GET  /api/v1/auth/oidc/callback        OIDC 回调
```

---

## SP5 数据库迁移

新增表: `attachments`, `notification_preferences`, `audit_logs`

迁移文件: `alembic/versions/20260520_0007_sp5_collaboration_governance.py`

---

## SP5 验收标准

1. 工作项描述使用富文本编辑器，支持 Markdown 快捷输入和工具栏
2. 评论中输入 @ 弹出成员列表，选择后被提及者收到通知
3. 工作项详情页拖拽上传文件，附件列表正确显示
4. 粘贴截图到编辑器，自动上传并在内容中内联显示
5. 在通知偏好设置中自定义"只在被 @ 时发邮件"
6. 管理员查看审计日志，可按用户、操作类型、日期范围筛选
7. 审计日志记录了工作项创建、状态变更、权限修改等关键操作
8. Microsoft OAuth 登录流程端到端完成
9. GitHub OAuth 登录流程端到端完成
10. 文件上传限制（大小、类型）正确生效

---
---

# 全局数据库迁移汇总

| 迁移文件 | 新增表 | 关联子项目 |
|---------|--------|-----------|
| `0003_sp1_work_item_upgrade.py` | custom_fields, custom_field_values, saved_filters, time_logs | SP1 |
| `0004_sp2_ai_empowerment.py` | ai_schedule_suggestions, risk_alerts | SP2 |
| `0005_sp3_analytics_reporting.py` | sprint_snapshots, dashboards, dashboard_widgets | SP3 |
| `0006_sp4_integrations.py` | integrations, integration_events, outbound_webhooks | SP4 |
| `0007_sp5_collaboration_governance.py` | attachments, notification_preferences, audit_logs | SP5 |

**WorkItem 模型变更汇总（SP1）:**
新增列: `parent_id`, `start_date`, `due_date`, `original_estimate`, `remaining_estimate`, `completion_percentage`

**Notification 模型变更汇总（SP5）:**
新增列: `mention_context`, `related_entity_type`, `related_entity_id`

---

# 全局验收标准

全部子项目完成后，以下端到端场景应可完成:

1. **完整工作流:** 创建工作项 → AI 估算工时 → AI 建议排期 → 拖拽看板执行 → 记录工时 → AI 预测进度 → 冲刺结束 AI 回顾
2. **数据驱动决策:** 自定义仪表盘展示多维度数据 → 导出 PDF 报告 → AI 生成数据解读
3. **生态连通:** GitHub push 自动关联工作项 → CI 构建失败自动创建缺陷 → 飞书推送通知
4. **企业级安全:** Microsoft OAuth 登录 → 操作审计可追溯 → 通知规则精细化控制
5. **降级容错:** AI 不可用时核心功能正常 → 集成不可用时本地数据不受影响
