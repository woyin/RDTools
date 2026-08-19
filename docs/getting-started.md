# RDTools 快速开始指南

本文档面向运维管理员和开发者，帮助您首次部署 RDTools 项目。

---

## 1. 系统要求

| 组件 | 版本要求 |
|------|---------|
| Python | 3.14+ |
| [uv](https://docs.astral.sh/uv/) | 最新版 |
| Node.js | 24+ |
| npm | 9+ |
| Git | 任意可用版本 |

---

## 2. 目录结构

```
RDTools/
├── backend/          # FastAPI 后端
│   ├── app/          # 应用代码
│   ├── alembic/      # 数据库迁移
│   ├── tests/        # 测试
│   └── config.yaml   # 配置文件
├── frontend/         # React 前端
│   ├── src/          # 源代码
│   └── package.json
└── docs/             # 文档
```

---

## 3. 安装步骤

### 3.1 克隆仓库

```bash
git clone <仓库地址>
cd RDTools
```

### 3.2 后端环境准备

```bash
cd backend
uv sync --extra dev
```

`uv sync` 会读取 `pyproject.toml` 与锁文件，在项目内创建虚拟环境并安装依赖；`--extra dev` 额外安装 pytest、pyright、ruff 等开发工具。

### 3.3 前端依赖安装

```bash
cd ../frontend
npm ci
```

> 注：`recharts` 已包含在 `package.json` 依赖中，无需单独安装。

---

## 4. 配置说明

后端配置文件位于 `backend/config.yaml`。本地开发可直接使用默认值；如需覆盖，用环境变量 `RDTOOLS_<SECTION>__<KEY>` 即可（见 [部署与配置指南](./deployment.md) 第 6 节）。

关键配置项：

| 配置项 | 说明 | 本地开发建议值 |
|--------|------|-------------|
| `database.url` | 数据库连接地址 | `sqlite+aiosqlite:///./rdtools.db` |
| `app.secret_key` | 应用密钥（用于会话等） | 随机生成 32 字节以上字符串 |
| `auth.jwt_secret` | JWT 签名密钥 | 随机生成 32 字节以上字符串 |

> 安全提示：`secret_key` 和 `jwt_secret` 在生产环境中必须设置为高强度随机字符串，且建议使用相同值以避免认证异常。

---

## 5. 数据库迁移

初始化数据库表结构：

```bash
cd backend
uv run alembic upgrade head
```

---

## 6. 启动服务

### 启动后端

```bash
cd backend
uv run uvicorn app.main:app --reload --port 8000
```

后端默认运行在 `http://localhost:8000`。

### 启动前端

```bash
cd frontend
npm run dev
```

前端开发服务器默认运行在 `http://localhost:5173`。

---

## 7. 首次使用

1. 打开浏览器，访问 `http://localhost:5173`
2. 注册管理员账号或登录
3. 创建您的第一个项目

如需配置 OAuth 登录、AI 功能或生产环境部署，请参阅 [部署与配置指南](./deployment.md)。生产部署推荐直接使用仓库根目录的 Docker Compose 方案（见该指南第 1.1 节）。
