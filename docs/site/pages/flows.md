## 1. 本地体验

1. 执行 `scripts/quickstart.sh`，等待 `/health/readiness` 返回 200。
2. 浏览器打开 `http://127.0.0.1:8080`，用仓库外凭据文件中的演示管理员登录。
3. 凭据位于 `~/.config/rdtools-quickstart/quickstart.env`（mode 600），不写入仓库。

细节与停止命令见[快速开始](docs/quickstart.html)。

## 2. 事项流转与门禁

项目可按需启用流转门禁与看板容量限制；配置不满足时写入返回 HTTP 409，界面提供恢复操作。试点步骤、409 处理与回归验证见[事项流转与看板容量](docs/transition.html)。

## 3. 查询与保存过滤器

RQL 提供统一的查询端点、字段、函数与权限语义，可保存为过滤器并在看板与列表复用。语法与示例见[RQL 查询](docs/rql.html)。

## 4. 编码简报与交付证据

从事项生成编码任务、关联 GitHub 提交与交付证明、独立 AI 评审、解释 AI 影响，并把结果汇总到组合风险、团队基线与站内通知。完整说明见[编码简报与治理观测](docs/coding-governance.html)。

## 5. 合并与发布

- 每个 PR 运行 `CI`；所有检查通过后由仓库所有者评论 `/merge`，合并守卫执行合并。
- `master` 上的成功 `CI` 触发 `Container image` 构建镜像，并通过根 `compose.yaml` 的验收旅程后才发布镜像。
- 默认分支发布成功后调用 `CD`；未配置部署 webhook 时只确认镜像已发布。

流水线细节见[CI 与交付流水线](docs/ci.html)，主机侧操作见[部署](docs/deploy.html)。

## 6. 在线演示

演示入口位于 `/RDTools/demo/`，在浏览器内使用合成数据运行，不连接任何后端，也不发起外部请求。说明见[演示入口](docs/demo.html)。
