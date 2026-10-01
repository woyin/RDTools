# RDTools MCP Server 设计规格

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

> 日期：2026-05-25
> 状态：已批准

## 1. 目标

为 RDTools 添加 MCP (Model Context Protocol) 服务器，使 AI Agent（Claude Code、Cursor、Copilot 等）和自动化系统（CI/CD、Webhook）能够直接操作 RDTools 的所有数据实体，减少人工参与，提升系统准确性和自动化程度。

### 使用场景

1. **研发流程自动化**：CI/CD 流水线自动更新工作项状态（代码合并关闭 issue、测试通过更新状态为 Done）
2. **AI Agent 协作**：团队成员使用 Claude/Copilot 等 AI Agent 时，Agent 直接通过 MCP 创建/更新需求、工单、评论
3. **外部工具集成**：任何支持 MCP 协议的工具直接操作 RDTools 数据

### 兼容性目标

不绑定特定 Agent 工具，追求最大兼容性。支持 MCP 协议的 SSE 和 Streamable HTTP 两种传输方式。

## 2. 架构

### 2.1 部署模式：共享核心层

MCP Server 作为独立进程运行，与现有 FastAPI 后端共享数据库层和模型代码，不经过 HTTP API。

```
┌─────────────────────────────────────────────────┐
│  MCP Client (Agent)                              │
│  Claude Code / Cursor / Copilot / CI/CD          │
│  传输：SSE 或 Streamable HTTP                    │
└────────────────────┬────────────────────────────┘
                     │
┌────────────────────▼────────────────────────────┐
│  MCP Server (独立进程)                            │
│  backend/mcp_server/                             │
│  ├─ Transport Layer (SSE + Streamable HTTP)      │
│  ├─ Auth Middleware (API Key + JWT)               │
│  ├─ Tool Registry (~70 Tools)                    │
│  └─ Session Manager                              │
└────────────────────┬────────────────────────────┘
                     │ import（共享代码）
┌────────────────────▼────────────────────────────┐
│  app/ (共享层)                                    │
│  ├─ core/   — config, database, security, perms  │
│  ├─ models/ — 30+ SQLAlchemy 模型                │
│  └─ */service — 各模块业务逻辑                    │
└────────────────────┬────────────────────────────┘
                     │
┌────────────────────▼────────────────────────────┐
│  PostgreSQL / SQLite (共享数据库)                 │
└─────────────────────────────────────────────────┘
```

关键设计决策：
- MCP Server 直接 import 现有 `app/` 下的 models、services、core
- Tool 调用现有 service 方法，复用业务逻辑和校验，不走 HTTP
- 两个进程读写同一个数据库，变更实时可见
- 独立启动配置，不影响现有后端

### 2.2 现有后端零改动

现有 FastAPI 应用不做任何修改。MCP Server 仅作为新的消费者接入共享层。

## 3. Tool 注册表

采用 **1:1 映射** 模式：每个实体的每个操作对应一个 MCP Tool。预计 ~70 个 Tool。

### 3.1 命名规范

- **CRUD**: `list_{entity}s` / `get_{entity}` / `create_{entity}` / `update_{entity}` / `delete_{entity}`
- **特殊操作**: `动词_实体`，如 `transition_work_item`、`start_sprint`、`close_sprint`
- **AI 操作**: `ai_动作` 前缀
- **只读实体**: AuditLog、RiskAlert 等只有 list/get

### 3.2 按模块分组的 Tool 列表

#### 核心工作流 (8 Tools)

| Tool | 描述 |
|------|------|
| `list_work_items` | 列出工作项，支持按项目/Sprint/状态/负责人过滤 |
| `get_work_item` | 获取单个工作项详情 |
| `create_work_item` | 创建工作项 |
| `update_work_item` | 更新工作项 |
| `delete_work_item` | 删除工作项 |
| `transition_work_item` | 变更工作项状态（遵循状态机规则） |
| `assign_work_item` | 分配工作项给用户 |
| `bulk_update_work_items` | 批量更新工作项 |

#### 需求管理 (5 Tools)

| Tool | 描述 |
|------|------|
| `list_requirements` | 列出需求 |
| `get_requirement` | 获取需求详情 |
| `create_requirement` | 创建需求 |
| `update_requirement` | 更新需求 |
| `delete_requirement` | 删除需求 |

#### 缺陷管理 (5 Tools)

| Tool | 描述 |
|------|------|
| `list_issues` | 列出缺陷 |
| `get_issue` | 获取缺陷详情 |
| `create_issue` | 创建缺陷 |
| `update_issue` | 更新缺陷 |
| `delete_issue` | 删除缺陷 |

#### 项目与组织 (16 Tools)

**Project (5)**: `list_projects`, `get_project`, `create_project`, `update_project`, `delete_project`

**Portfolio (5)**: `list_portfolios`, `get_portfolio`, `create_portfolio`, `update_portfolio`, `delete_portfolio`

**Team (6)**: CRUD + `add_team_member`, `remove_team_member`

#### 迭代与发布 (12 Tools)

**Sprint (6)**: CRUD + `start_sprint`, `close_sprint`

**Release (6)**: CRUD + `start_release`, `generate_release_notes`

#### 测试管理 (10 Tools)

**TestCase (5)**: `list_test_cases`, `get_test_case`, `create_test_case`, `update_test_case`, `delete_test_case`

**TestRun (5)**: `list_test_runs`, `get_test_run`, `create_test_run`, `update_test_run`, `delete_test_run`

#### SP1 扩展 (8 Tools)

**CustomField (4)**: `list_custom_fields`, `get_custom_field`, `create_custom_field`, `update_custom_field`

**SavedFilter (4)**: `list_saved_filters`, `get_saved_filter`, `create_saved_filter`, `delete_saved_filter`

#### SP2 AI 能力 (5 Tools)

| Tool | 描述 |
|------|------|
| `ai_analyze_requirement` | 分析需求质量和完整性 |
| `ai_suggest_schedule` | 排期建议 |
| `ai_detect_risks` | 风险检测 |
| `ai_estimate_effort` | 工作量估算 |
| `ai_generate_test_cases` | 自动生成测试用例 |

#### SP3 报表与仪表盘 (6 Tools)

**Dashboard (4)**: `list_dashboards`, `get_dashboard`, `create_dashboard`, `update_dashboard`

**Report (2)**: `export_sprint_report`, `export_defect_report`

#### SP4 集成 (6 Tools)

**Integration (4)**: `list_integrations`, `get_integration`, `create_integration`, `delete_integration`

**Webhook (2)**: `list_webhooks`, `trigger_webhook`

#### SP5 协作与治理 (8 Tools)

**Comment (4)**: `list_comments`, `create_comment`, `update_comment`, `delete_comment`

**Attachment (2)**: `list_attachments`, `upload_attachment`

**Wiki (2)**: `list_wiki_pages`, `get_wiki_page`

#### 其他 (6 Tools)

**TimeLog (2)**: `list_time_logs`, `create_time_log`

**Notification (2)**: `list_notifications`, `update_notification_preferences`

**AuditLog (只读, 1)**: `list_audit_logs`

**Risk (1)**: `list_risks`

## 4. 认证与授权

### 4.1 双模式认证

#### 模式 A：API Key（自动化场景）

- 适用：CI/CD、Webhook 回调、后台 Agent
- 传递：`Authorization: Bearer rdtools_sk_xxx`
- 绑定系统用户，继承该用户角色权限
- 可限定 Key 的项目/实体作用域
- 通过 Web UI 或 API 管理（创建/吊销/轮换）
- Key 只存 SHA-256 哈希，不存明文

#### 模式 B：JWT（个人 Agent 场景）

- 适用：Claude Code、Cursor 等个人工具
- 传递：`Authorization: Bearer eyJhbG...`
- 复用现有 `security.py` 的 JWT 解码
- 完全继承用户的角色和项目权限
- 跟随现有 JWT 过期策略

### 4.2 中间件处理流程

1. 请求到达 → Auth Middleware 提取 Bearer Token
2. 判断前缀：`rdtools_sk_` → API Key 路径；否则 → JWT 路径
   - API Key 路径：查 `api_keys` 表 → 验证有效性 → 加载绑定用户 + 作用域
   - JWT 路径：复用 `security.py` 的 `decode_token()` → 加载用户身份
3. 权限检查：复用 `permissions.py` 的 `require_permission()` 逻辑
4. 注入当前用户到 Tool Context

### 4.3 新增数据库表：api_keys

| 字段 | 类型 | 说明 |
|------|------|------|
| id | UUID | 主键 |
| name | string | Key 显示名称（如 "CI/CD Pipeline"） |
| key_hash | string | SHA-256 哈希 |
| key_prefix | string | `rdtools_sk_` + 前 8 位，用于展示识别 |
| user_id | FK → users | 绑定的系统用户 |
| scope_projects | JSON | 可访问的项目 ID 列表（空=全部） |
| scope_entities | JSON | 可操作的实体类型列表（空=全部） |
| is_active | boolean | 是否启用 |
| expires_at | datetime, nullable | 过期时间 |
| last_used_at | datetime, nullable | 最后使用时间 |
| created_at | datetime | 创建时间 |

## 5. 传输协议

### 5.1 双协议支持

| 协议 | 端点 | 兼容 | 场景 |
|------|------|------|------|
| SSE | `GET /sse` + `POST /messages` | Claude Code, Cursor, Windsurf | 长会话 Agent |
| Streamable HTTP | `POST /mcp` | 新一代客户端, CI/CD | 短连接、脚本 |

客户端首次连接时协商协议，无需手动配置。

### 5.2 依赖

- MCP SDK：`mcp` 官方 Python SDK (FastMCP)
- HTTP 层：Starlette（FastAPI 已依赖）
- ASGI：uvicorn（现有依赖）
- 新增依赖：仅 `mcp` 一个包

## 6. 目录结构

```
backend/
├── app/                          # 现有 FastAPI 应用（不改动）
│   ├── core/                     # 共享：config, database, security, permissions
│   ├── models/                   # 共享：30+ 数据模型
│   ├── work_items/               # 共享：service 层
│   └── ... (其余模块)
│
├── mcp_server/                   # MCP 服务器（新增）
│   ├── __init__.py
│   ├── server.py                 # FastMCP 实例 + 启动入口
│   ├── config.py                 # MCP 专属配置
│   ├── auth.py                   # API Key + JWT 双模式中间件
│   ├── transports.py             # SSE + Streamable HTTP 注册
│   ├── session.py                # 会话管理
│   ├── tools/                    # Tool 定义（每个模块一个文件）
│   │   ├── __init__.py           # 自动注册所有 tools
│   │   ├── work_items.py
│   │   ├── requirements.py
│   │   ├── issues.py
│   │   ├── projects.py
│   │   ├── portfolios.py
│   │   ├── teams.py
│   │   ├── sprints.py
│   │   ├── releases.py
│   │   ├── test_cases.py
│   │   ├── test_runs.py
│   │   ├── custom_fields.py
│   │   ├── filters.py
│   │   ├── time_logs.py
│   │   ├── comments.py
│   │   ├── attachments.py
│   │   ├── wiki.py
│   │   ├── dashboards.py
│   │   ├── reports.py
│   │   ├── integrations.py
│   │   ├── webhooks.py
│   │   ├── notifications.py
│   │   ├── audit_logs.py
│   │   ├── risks.py
│   │   └── ai.py
│   ├── resources/                # MCP Resources（可选）
│   └── prompts/                  # MCP Prompts（可选）
│
├── mcp_run.py                    # 启动脚本
├── config.yaml                   # 现有配置（追加 mcp 段）
└── pyproject.toml                # 追加 mcp 依赖
```

## 7. Tool 实现模式

### 7.1 典型 Tool 结构

```python
from mcp.server.fastmcp import tool
from app.work_items.service import WorkItemService
from app.work_items.schemas import WorkItemCreate
from mcp_server.auth import get_current_user
from mcp_server.session import get_db_session

@tool
async def create_work_item(
    title: str,
    project_id: str,
    item_type: str = "task",
    priority: str = "medium",
    description: str | None = None,
    assignee_id: str | None = None,
    sprint_id: str | None = None,
    parent_id: str | None = None,
) -> str:
    """在指定项目中创建一个新的工作项。"""
    user = get_current_user()
    async with get_db_session() as db:
        service = WorkItemService(db)
        item = await service.create(
            WorkItemCreate(
                title=title, project_id=project_id,
                item_type=item_type, priority=priority,
                description=description, assignee_id=assignee_id,
                sprint_id=sprint_id, parent_id=parent_id,
            ),
            current_user=user,
        )
    return f"已创建工作项 {item.key}: {item.title} (状态: {item.status})"
```

### 7.2 响应格式

- **写操作**：返回人类可读确认文本，如 `"已创建工作项 RD-42: 用户登录页 (状态: todo)"`
- **读操作**：返回结构化 JSON 文本，如 `'[{"key":"RD-42","title":"...","status":"todo"}]'`
- **列表操作**：默认分页 20 条，Agent 可指定 page/size

### 7.3 错误处理

| 错误类型 | 处理方式 |
|----------|----------|
| 业务异常（项目不存在等） | 返回结构化错误文本，Agent 可理解并重试 |
| 权限不足 | 明确告知缺少哪个权限 |
| 参数校验失败 | 返回具体哪个字段不合法及合法值范围 |
| 数据库/网络错误 | 通用错误提示，不暴露内部细节 |

所有错误以纯文本返回（MCP 规范），Agent 可直接读给用户。

## 8. 配置集成

在现有 `config.yaml` 中追加 `mcp` 段：

```yaml
mcp:
  enabled: true
  host: 0.0.0.0
  port: 8081
  auth:
    require_auth: true
    allow_api_key: true
    allow_jwt: true
```

支持环境变量覆盖：`RDTOOLS_MCP_PORT=8081` 等。

## 9. 测试策略

- **单元测试**：每个 Tool 文件对应一个 test 文件，mock service 层
- **集成测试**：启动真实 MCP Server，用 MCP Client 调用验证端到端
- **认证测试**：API Key 和 JWT 两种模式各测一组
- **复用现有基础设施**：`tests/conftest.py` 的 db fixture 直接复用

## 10. 范围与边界

### 包含

- MCP Server 核心实现（传输、认证、Tool 注册）
- ~70 个 Tool 定义（覆盖全部 30+ 实体）
- API Key 管理的数据库迁移
- API Key 管理的 CLI 脚本（创建/吊销/列表），作为 Web UI 就绪前的临时管理手段
- 单元测试和集成测试
- 配置集成

### 不包含

- FastAPI 后端的任何修改
- 前端 API Key 管理 UI（后续迭代）
- MCP Resources 和 Prompts 的具体实现（预留目录，后续按需）
- Web UI 上的 Agent 使用监控面板
