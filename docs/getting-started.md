# RDTools 快速开始

更新日期：2026-09-30。本地开发使用 FastAPI、React/Vite 和 SQLite，生产使用 PostgreSQL。[产品与计划入口](README.md)说明已验证行为和仍待交付的能力。

## 准备环境

依赖要求来自当前项目配置：Python 3.14、uv、Node.js 24 和 npm。项目主要目录为 backend、frontend 和 docs。完整检查与生产操作见[仓库 README](../README.md)。

## 启动本地服务

在项目根目录进入后端，安装依赖、迁移并启动：

```bash
cd backend
uv sync --extra dev
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

另开终端，从项目根目录启动前端：

```bash
cd frontend
npm ci
npm run dev
```

前端当前默认端口为 **3000**，由 frontend/vite.config.js 指定；如果端口被占用，以 Vite 打印地址为准。后端为 http://localhost:8000，前端通过 /api 代理请求。

首次可在本地允许注册时创建普通账号；需要管理员时，在 backend 使用交互式命令：

```bash
uv run python -m app.cli create-admin --username admin --email admin@example.com
```

## 配置 AI

保留已有仓库根 .env，不要用示例覆盖。AI 模型配置识别 CPA_BASE_URL、CPA_API_KEY、单个 CPA_MODELS，也识别 RDTOOLS_AI__PROVIDERS__OPENAI__API_BASE、API_KEY、MODEL。优先级为进程环境、backend/.env、仓库根 .env；同一来源原生变量优于 CPA 别名。

自动 dotenv 读取只覆盖模型配置，不表示所有数据库、邮件或应用变量均从根 .env 自动加载。本地其他配置使用 RDTOOLS_<SECTION>__<KEY> 进程环境或 backend/config.yaml；Compose 有独立环境映射。测试设置 RDTOOLS_DOTENV_DISABLED=1，不读取用户密钥。

本轮已核验本地模型配置加载，尚未重跑网关调用。Embedding 未配置时使用关键词模式，邮件必须另外配置 SMTP。详情需求完善/拆分仍在计划内；独立助手固定回答不能当作 AI 成功凭据。

## 数据库与生产

本地默认库为 backend/rdtools.db。迁移前保留实际数据备份；若已有库版本与结构不一致，先诊断，不用手工补列或 stamp 冒充正常升级。

生产步骤见[部署配置](deployment.md)。当前要求 WEB_CONCURRENCY=1；示例 .env 中若为 2，部署前需改为 1。应用 secret_key 与 JWT secret 使用不同随机值，不沿用示例默认值。生产关闭公开注册，用管理员 CLI 或配置登录方式创建账号。

## 开始使用

创建项目，在 /work-items 创建或审阅事项，使用 /browse/项目编号 打开详情。看板和 Backlog 分别位于 /projects/项目key/board、/projects/项目key/backlog。完整使用与限制见[用户指南](user-guide.md)。当前计划不迁移 JIRA 数据，试点直接使用新项目。
