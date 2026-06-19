# RDTools Worker - Cloudflare Workers Port

RDTools 的 Cloudflare Workers 移植版本，使用 D1 作为主数据库，配合 KV、R2 和 Queues 实现完整的研发管理功能。

## 架构概览

### Cloudflare 服务使用
- **D1**: SQLite 数据库，存储所有结构化数据（用户、项目、工作项、需求、问题、sprint 等）
- **KV**: 缓存和会话存储
- **R2**: 附件存储（上传文件）
- **Queues**: 异步任务处理
- **Workers AI**: AI 功能集成（可选）

### 技术栈
- **运行时**: Cloudflare Workers (V8 Isolate)
- **框架**: Hono (轻量级 Web 框架)
- **语言**: TypeScript
- **数据库**: D1 (SQLite)
- **认证**: JWT + bcrypt (纯 Crypto API，无 Node.js 依赖)

## 项目结构

```
worker/
├── src/
│   ├── index.ts                 # 主入口，路由挂载
│   ├── lib/
│   │   ├── bindings.ts          # Cloudflare 绑定类型定义
│   │   ├── db.ts                # D1 数据库辅助函数
│   │   ├── errors.ts            # 错误处理工具
│   │   ├── hash.ts              # 密码哈希 (bcrypt)
│   │   ├── jwt.ts               # JWT 生成与验证
│   │   ├── response.ts          # 响应格式化
│   │   ├── uuid.ts              # UUID 生成
│   │   ├── validate.ts          # Zod 验证工具
│   │   └── crud.ts              # 通用 CRUD 工厂
│   ├── middleware/
│   │   └── auth.ts              # 认证中间件
│   ├── routes/
│   │   ├── ai/router.ts         # AI 服务路由
│   │   ├── attachments/router.ts
│   │   ├── auth/router.ts       # 认证路由
│   │   ├── comments/router.ts
│   │   ├── dashboards/router.ts
│   │   ├── issues/router.ts
│   │   ├── notifications/router.ts
│   │   ├── projects/router.ts
│   │   ├── releases/router.ts
│   │   ├── requirements/router.ts
│   │   ├── sprints/router.ts
│   │   ├── teams/router.ts
│   │   ├── wiki/router.ts
│   │   └── work_items/router.ts
│   └── services/
│       └── ai.ts                # AI 服务抽象
├── migrations/
│   └── 0001_initial_schema.sql  # D1 数据库迁移（100+ 条 SQL）
├── wrangler.toml                # Workers 配置
├── package.json
└── tsconfig.json
```

## 快速开始

### 1. 安装依赖

```bash
cd worker
npm install
```

### 2. 创建 D1 数据库

```bash
npx wrangler d1 create rdtools
```

复制输出的 `database_id` 到 `wrangler.toml`。

### 3. 应用数据库迁移

```bash
npx wrangler d1 migrations apply rdtools --local
```

### 4. 设置 Secrets

```bash
npx wrangler secret put JWT_SECRET
npx wrangler secret put AI_OPENAI_API_KEY
npx wrangler secret put AI_OPENAI_API_BASE
npx wrangler secret put AI_OPENAI_MODEL
```

### 5. 本地开发

```bash
npx wrangler dev
```

服务器将在 `http://localhost:8787` 启动。

### 6. 部署到生产环境

```bash
npx wrangler deploy
```

## API 端点

所有 API 端点都以 `/api/v1` 为前缀，与 Python 后端保持一致。

### 认证
- `POST /api/v1/auth/register` - 注册用户
- `POST /api/v1/auth/login` - 用户登录
- `GET /api/v1/auth/me` - 获取当前用户信息

### 项目管理
- `GET /api/v1/projects` - 列出项目
- `POST /api/v1/projects` - 创建项目
- `GET /api/v1/projects/:id` - 获取项目详情
- `PUT /api/v1/projects/:id` - 更新项目
- `DELETE /api/v1/projects/:id` - 删除项目

### 工作项
- `GET /api/v1/work-items` - 列出工作项
- `POST /api/v1/work-items` - 创建工作项
- `GET /api/v1/work-items/:id` - 获取工作项详情
- `PUT /api/v1/work-items/:id` - 更新工作项
- `DELETE /api/v1/work-items/:id` - 删除工作项

### 需求管理
- `GET /api/v1/requirements` - 列出需求
- `POST /api/v1/requirements` - 创建需求
- `GET /api/v1/requirements/:id` - 获取需求详情
- `PUT /api/v1/requirements/:id` - 更新需求
- `DELETE /api/v1/requirements/:id` - 删除需求

### 问题跟踪
- `GET /api/v1/issues` - 列出问题
- `POST /api/v1/issues` - 创建问题
- `GET /api/v1/issues/:id` - 获取问题详情
- `PUT /api/v1/issues/:id` - 更新问题
- `DELETE /api/v1/issues/:id` - 删除问题

### Sprint 管理
- `GET /api/v1/sprints` - 列出 Sprint
- `POST /api/v1/sprints` - 创建 Sprint
- `GET /api/v1/sprints/:id` - 获取 Sprint 详情
- `PUT /api/v1/sprints/:id` - 更新 Sprint
- `DELETE /api/v1/sprints/:id` - 删除 Sprint

### Wiki
- `GET /api/v1/wiki/spaces` - 列出 Wiki 空间
- `POST /api/v1/wiki/spaces` - 创建 Wiki 空间
- `GET /api/v1/wiki/spaces/:id` - 获取空间详情
- `PUT /api/v1/wiki/spaces/:id` - 更新空间
- `DELETE /api/v1/wiki/spaces/:id` - 删除空间

### 团队管理
- `GET /api/v1/teams` - 列出团队
- `POST /api/v1/teams` - 创建团队
- `GET /api/v1/teams/:id` - 获取团队详情
- `PUT /api/v1/teams/:id` - 更新团队
- `DELETE /api/v1/teams/:id` - 删除团队

### 发布管理
- `GET /api/v1/releases` - 列出版本
- `POST /api/v1/releases` - 创建版本
- `GET /api/v1/releases/:id` - 获取版本详情
- `PUT /api/v1/releases/:id` - 更新版本
- `DELETE /api/v1/releases/:id` - 删除版本

### 评论
- `GET /api/v1/comments` - 列出评论
- `POST /api/v1/comments` - 创建评论
- `GET /api/v1/comments/:id` - 获取评论详情
- `PUT /api/v1/comments/:id` - 更新评论
- `DELETE /api/v1/comments/:id` - 删除评论

### 仪表板
- `GET /api/v1/dashboards` - 列出仪表板
- `POST /api/v1/dashboards` - 创建仪表板
- `GET /api/v1/dashboards/:id` - 获取仪表板详情
- `PUT /api/v1/dashboards/:id` - 更新仪表板
- `DELETE /api/v1/dashboards/:id` - 删除仪表板

### 附件
- `POST /api/v1/attachments` - 上传附件（multipart/form-data）
- `GET /api/v1/attachments/:id` - 下载附件
- `DELETE /api/v1/attachments/:id` - 删除附件

### 通知
- `GET /api/v1/notifications` - 列出通知
- `POST /api/v1/notifications/:id/read` - 标记为已读

### AI 功能
- `POST /api/v1/ai/chat` - AI 聊天
- `POST /api/v1/ai/analyze` - AI 分析

## 数据库表结构

D1 迁移创建了 40+ 个表，包括：

- **核心表**: users, projects, work_items, requirements, issues, sprints
- **Wiki**: wiki_spaces, wiki_pages, wiki_page_versions, wiki_comments
- **团队**: teams, team_members, project_teams
- **发布**: releases, release_items
- **评论**: comments
- **附件**: attachments
- **仪表板**: dashboards
- **通知**: notifications
- **审计**: audit_logs

## 特性

### ✅ 已实现
- 完整的 RESTful API（与 Python 后端接口兼容）
- JWT 认证与授权
- 密码哈希（bcrypt，使用 Web Crypto API）
- D1 数据库 CRUD 操作
- R2 附件上传/下载
- KV 缓存
- Zod 请求验证
- 统一错误处理
- CORS 支持
- TypeScript 类型安全

### 🔄 部分实现
- AI 服务（基础架构已就绪，需要配置 API Key）
- 实时通知（需要 WebSocket 或 SSE 实现）

### ⏳ 待实现
- Workers AI 集成（替代 OpenAI API）
- Durable Objects（用于实时协作）
- Cron Triggers（定时任务）
- 完整的前端适配

## 测试

运行端到端测试：

```bash
# 启动开发服务器
npx wrangler dev &

# 运行测试脚本
bash /tmp/test_endpoints.sh

# 停止服务器
pkill -f wrangler
```

## 部署

### 本地开发
```bash
npx wrangler dev
```

### 生产部署
```bash
# 应用远程数据库迁移
npx wrangler d1 migrations apply rdtools --remote

# 部署 Worker
npx wrangler deploy
```

## 配置

编辑 `wrangler.toml` 以配置：
- 项目名称
- 兼容性日期
- D1 数据库绑定
- KV 命名空间
- R2 存储桶
- 队列绑定
- 环境变量

## 性能优势

相比 Python FastAPI 版本：
- **冷启动**: ~50ms (Workers) vs ~2-3s (Python)
- **延迟**: 全球边缘分布 < 50ms vs 单一区域 100-300ms
- **扩展性**: 自动扩展，无服务器限制 vs 需要配置负载均衡
- **成本**: 按请求计费 vs 按实例计费

## 限制

- **请求大小**: 100MB（Workers 限制）
- **执行时间**: 30 秒 CPU 时间
- **内存**: 128MB
- **D1 大小**: 10GB（免费计划）

## 开发指南

### 添加新路由

1. 在 `src/routes/<domain>/router.ts` 创建路由
2. 在 `src/index.ts` 中注册路由
3. 如需新表，添加到 `migrations/0001_initial_schema.sql`

### 添加新中间件

在 `src/middleware/` 创建中间件，然后在路由中使用：

```typescript
import { authMiddleware } from '../middleware/auth.js';

router.use('*', authMiddleware);
```

## 迁移状态

| 组件 | 状态 |
|------|------|
| 认证系统 | ✅ 完成 |
| 项目管理 | ✅ 完成 |
| 工作项管理 | ✅ 完成 |
| 需求管理 | ✅ 完成 |
| 问题跟踪 | ✅ 完成 |
| Sprint 管理 | ✅ 完成 |
| Wiki | ✅ 完成 |
| 团队管理 | ✅ 完成 |
| 发布管理 | ✅ 完成 |
| 评论系统 | ✅ 完成 |
| 附件存储 | ✅ 完成 |
| 仪表板 | ✅ 完成 |
| AI 功能 | 🔄 基础架构 |

## 许可证

与 RDTools 主项目相同
