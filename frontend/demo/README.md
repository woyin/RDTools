# RDTools 公开演示（OSS08）

独立的纯静态演示站点：**不连接后端、不登录、不调用真实 AI、无任何外部网络请求**。全部数据为合成中文内容，修改只保存在本机浏览器 localStorage（命名空间 `rdtools-demo:v1`），可一键重置。

## 构建

```bash
# 先在 frontend/ 安装依赖（npm ci，由维护者/CI 执行；本目录脚本不联网安装）
node frontend/demo/build.mjs
# 产物：frontend/dist-demo/（已忽略入库），资源基路径 /RDTools/demo/
```

可选环境变量：

- `DEMO_BASE`：覆盖资源基路径（默认 `/RDTools/demo/`）。
- `DEMO_OUT`：覆盖输出目录（默认 `frontend/dist-demo`）。与文档站拼接时可构建到临时目录，再交给 `scripts/build-oss-site.mjs --stitch <站点根> --demo-app <该目录>`。

## 浏览器验收

```bash
node frontend/demo/e2e-demo.mjs [distDir]
```

断言：0 外部请求、0 控制台错误、看板过滤/拖拽/按钮流转、事项编辑与验收勾选、验收追溯过滤、AI 复核结论、报告切换迭代、刷新后持久化、深链刷新、重置恢复初始快照、CSP `connect-src 'none'` 阻断 `/api/v1` 请求。截图落盘 `/tmp/oss08-demo-shots/`。

## 范围与文件

- 本目录（`frontend/demo/`）为 OSS08 独占范围；不修改生产入口 `frontend/index.html`、`frontend/src/main.jsx`、`frontend/vite.config.js`、`frontend/package.json` 与任何 API 客户端。
- 复用真实组件与样式：`frontend/src/index.css`（Tailwind）、`EmptyState`、`NumberCard`、`ChartWidget`、`VelocityChart`、`BurndownChart`、`DefectDistributionChart`；Markdown 渲染沿用 `marked` + `DOMPurify`（不引入 API 客户端）。
- 页面（HashRouter，适配 Pages 子路径）：`#/` 项目概览、`#/board` 看板、`#/work-items` 事项池、`#/work-items/:id` 事项详情、`#/traceability` 验收追溯、`#/ai-efficiency` AI 效能、`#/reports` 迭代报告。
- 构建产物不入库：输出目录内写入 `.gitignore`（`*`）。
