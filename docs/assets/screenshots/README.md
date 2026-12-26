# RDTools 截图（docs/assets/screenshots）

全部截图来自本机隔离快速体验栈 `rdtools-quickstart`（合成项目 DEMO，合成数据），
由 `recapture.mjs` 通过 Playwright 在真实运行页面上自动捕获，未做任何页面伪造。

## 图片清单

| 文件 | 页面 | 说明 |
|---|---|---|
| 01-login.png | /login | 登录页与新品牌标识 |
| 02-my-work.png | /my-work | 我的工作（按状态分组的事项工作台） |
| 03-work-items.png | /work-items | 事项池（RQL 筛选与事项详情面板） |
| 04-board.png | /projects/DEMO/board | 项目看板（4 列、WIP 上限、合成迭代 1） |
| 05-ai-governance.png | /ai-governance | AI4Coding 双闸门治理与试点观测 |

## 复拍方法

1. 先启动隔离体验栈（仓库根目录）：
   ```bash
   ./scripts/quickstart.sh
   ```
   凭据写入仓库外 `~/.config/rdtools-quickstart/quickstart.env`（mode 600）。
2. 在仓库根目录执行：
   ```bash
   QUICKSTART_ENV_FILE=/path/to/quickstart.env node docs/assets/screenshots/recapture.mjs
   ```
   脚本会：
   - 读取外部 `quickstart.env` 的管理员账号与端口（不打印口令）；
   - 经本机 `127.0.0.1` API 幂等补齐合成演示数据（仅合成项目 DEMO 的 1 个合成迭代与 10 条合成事项）；
   - 用 `frontend/node_modules` 中的 Playwright（Chromium）登录并逐页截图；
   - 断言：页面关键文字出现、无外部网络请求、可见文本不含宿主路径/个人标识、PNG 无元数据块；
   - 日志写入 `/tmp/ossshots.log`，页面文本写入 `/tmp/ossshots-text.json`。

## 约束

- 仅使用合成内容（`demo-admin@example.test`、DEMO 合成项目），不含真实资料、凭据或宿主路径；
- 截图不含浏览器窗口边框/书签栏/系统用户名，PNG 文件无 EXIF/tEXt 元数据；
- 需要 AI 能力的面板在无 AI 密钥时保持「AI 服务未配置」的真实提示，不做遮盖。
