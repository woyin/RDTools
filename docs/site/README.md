# docs/site — RDTools 公开文档门户（OSS06）

纯静态、零第三方依赖、零外部脚本与跟踪的中文优先文档门户源码。

## 线上地址

文档门户与演示已由 `.github/workflows/pages.yml` 发布到 GitHub Pages，每次 `master` 推送自动重建（匿名访问均返回 200）：

| 地址 | 内容 |
| --- | --- |
| <https://woyin.github.io/RDTools/> | 文档门户首页（14 页） |
| <https://woyin.github.io/RDTools/docs/overview.html> | 项目概览（来自 `README.md`） |
| <https://woyin.github.io/RDTools/docs/<slug>.html> | 各文档页：`quickstart`、`demo`、`flows`、`transition`、`rql`、`coding-governance`、`deploy`、`ci`、`governance`、`security`、`roadmap`、`en` |
| <https://woyin.github.io/RDTools/demo/> | 公开演示（Hash 路由，如 `#/work-items`、`#/board`） |
| <https://woyin.github.io/RDTools/search-index.json> | 站内检索索引 |

项目发行页：<https://github.com/woyin/RDTools/releases/tag/v0.1.0>（v0.1.0，2026-12-26）；固定版镜像 `ghcr.io/woyin/rdtools-oss:0.1.0`（单平台 `linux/amd64`）。

## 目录

| 路径 | 说明 |
| --- | --- |
| `site.config.mjs` | 页面清单、导航分组、仓库路径 → 站点页映射、站点基础路径 |
| `pages/*.md` | 门户自有页面（首页、关键流程、演示入口、英文入口兜底） |
| `assets/site.css` | 响应式样式（含深浅色变量、移动端抽屉导航、表格/代码块） |
| `assets/site.js` | 主题切换与移动端导航开关（同源脚本） |
| `assets/search.js` | 站内检索：读取 `search-index.json`，纯前端过滤，支持 `/` 聚焦与方向键 |
| `assets/rdtools-mark.svg`、`favicon.svg` | 站点自有品牌标记（原创，不使用模板图标） |

构建脚本在 `scripts/build-oss-site.mjs`，测试在 `scripts/build-oss-site.test.mjs`。

## 内容边界

只收录公开仓库中明确公开的文档：`README.md`、`deploy/README.md`、`deploy/quickstart/README.md`、`GOVERNANCE.md`、`CONTRIBUTING.md`、`SECURITY.md`、`ROADMAP.md`、`CHANGELOG.md`、`docs/ci.md`、`docs/rql.md`、`docs/transition-governance.md`、`docs/coding-governance.md`、`docs/enterprise-security-ops.md`（以及 `README.en.md` 存在时的英文入口）。
`docs/plans/` 等内部计划、归档与验收目录**不打包**；正文中指向仓库其它路径的链接改写为 GitHub 链接，不复制内容。

## 构建

```sh
node scripts/build-oss-site.mjs --out /tmp/rdtools-oss-site
node --test scripts/build-oss-site.test.mjs
```

`--out` 默认 `<tmp>/rdtools-oss-site`，每次清空重建；产物包含 `index.html`、`docs/*.html`、`assets/`、`search-index.json`、`404.html`、`.nojekyll`、`manifest.json`。

## Pages 集成（拼入 `frontend/dist-demo/`）

演示入口由独立应用 `frontend/demo/`（base 默认 `/RDTools/demo/`）提供；本脚本只负责把演示产物放进 `dist-demo/demo/`，把文档门户放进站点根。

```sh
# 1. 安装前端依赖（不修改依赖清单）
cd frontend && npm ci && cd ..

# 2. 构建演示产物到临时目录（base 由 frontend/demo/vite.config.js 默认 /RDTools/demo/ 提供）
cd frontend && npx vite build --config demo/vite.config.js --outDir /tmp/rdtools-demo-app --emptyOutDir && cd ..

# 3. 构建文档站并拼装：/RDTools/ 为文档，/RDTools/demo/ 为演示（与 pages.yml 相同的临时目录）
node scripts/build-oss-site.mjs --out /tmp/rdtools-oss-site --stitch /tmp/rdtools-pages/dist-demo --demo-app /tmp/rdtools-demo-app

# 4. 验收
node --test scripts/build-oss-site.test.mjs

# 5. 本地预览（与 Pages 相同的 /RDTools/ 子路径）
mkdir -p /tmp/rdtools-preview && ln -sfn /tmp/rdtools-pages/dist-demo /tmp/rdtools-preview/RDTools
cd /tmp/rdtools-preview && python3 -m http.server 8099
# 浏览器打开 http://127.0.0.1:8099/RDTools/ 与 http://127.0.0.1:8099/RDTools/demo/
```

> 注意：`frontend/demo/build.mjs` 会把演示产物直接写到 `frontend/dist-demo/` 根目录（供演示单独预览）。若用它，请先复制/移动到 `dist-demo/demo/`，再执行第 3 步拼入文档门户，避免两者在根目录互相覆盖。

部署目录结构：

```
frontend/dist-demo/
├── index.html              # /RDTools/
├── 404.html                # 子路径兜底（唯一使用 /RDTools/ 根绝对路径的页面）
├── search-index.json
├── assets/                 # 全部相对路径引用
├── docs/<slug>.html        # 深链：/RDTools/docs/<slug>.html
└── demo/                   # 前端演示产物，入口 /RDTools/demo/
```

`frontend/dist-demo/` 是构建产物，请加入 `.gitignore` 或提交前删除，勿入库。
