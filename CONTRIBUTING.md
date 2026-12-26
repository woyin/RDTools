# 贡献指南 / Contributing

欢迎提交 Issue 与 Pull Request。Issues and pull requests are welcome.

## 需求与缺陷 / Issues

- 使用 [.github/ISSUE_TEMPLATE/](.github/ISSUE_TEMPLATE/) 中的模板提交缺陷或功能请求。
- Use the templates in [.github/ISSUE_TEMPLATE/](.github/ISSUE_TEMPLATE/) for bug reports and feature requests.
- 提交前请搜索现有 issue，避免重复。Search existing issues first to avoid duplicates.
- 不要在公开 issue 中披露漏洞细节，安全问题按 [SECURITY.md](SECURITY.md) 私下报告。

## 开发环境 / Development

- 后端：Go 1.26（见 `backend-go/go.mod`）。
- 前端：Node.js 与 `frontend/package.json` 中的依赖。
- 数据库：PostgreSQL 17；缓存：Redis。

构建与验证命令见 [README.md](README.md#verify)：

```bash
cd backend-go && go build ./... && go vet ./... && go run ./cmd/codecheck && go test -count=1 ./...
cd frontend && npm run generate:api-types && git diff --exit-code src/api/generated/schema.d.ts && npm run typecheck && npm run lint && npm test && npm run build
```

`go test ./...` 需要 `RDTOOLS_TEST_DATABASE_URL` 与 `RDTOOLS_TEST_REDIS_URL`；缺少时普通测试会失败并提示缺失变量，`go test -short ./...` 是纯静态运行。

## 提交与 PR 规范 / Commit and PR conventions

- 每个 PR 只做一个聚焦的改动。/ Keep one focused change per pull request.
- 为改动补充或更新测试。/ Add or update tests for the change.
- 提交信息沿用仓库历史的 Conventional Commits 前缀（`feat`、`fix`、`docs`、`ci`、`test`、`refactor`、`perf`、`chore`）。
- 不要提交真实数据、密钥、个人邮箱或本机绝对路径。/ Do not commit real data, secrets, personal emails or absolute local paths.
- 将 Git author email 设为 GitHub noreply 地址（例如 `ID+woyin@users.noreply.github.com`），避免在提交历史中公开个人邮箱。
- 填写 [.github/PULL_REQUEST_TEMPLATE.md](.github/PULL_REQUEST_TEMPLATE.md)。

## 合并流程 / Merge process

- 每个 PR 运行 `CI` 工作流；工作流映射见 [docs/ci.md](docs/ci.md)。
- 仓库所有者（GitHub 账号 `woyin`）在所有检查通过后评论 `/merge` 触发合并守卫；检查未通过的 PR 不会被合并。
- 在本地推送 `master` 前，`.githooks/pre-push` 会拒绝没有成功 `CI` 运行的提交（`git config core.hooksPath .githooks` 启用）。

## 许可证 / License

提交贡献即表示同意以 [MIT License](LICENSE) 授权；无需签署 CLA。By contributing, you agree that your contribution is licensed under the [MIT License](LICENSE). No CLA is required.

## 安全 / Security

不要在公开 issue、PR、讨论或提交中披露漏洞；通过 GitHub 私密漏洞上报提交（仓库 **Security → Report a vulnerability**，或 <https://github.com/woyin/RDTools/security/advisories/new>）。详见 [SECURITY.md](SECURITY.md)。

## 治理与路线 / Governance and roadmap

- 治理方式见 [GOVERNANCE.md](GOVERNANCE.md)。
- 已落地与候选路线见 [ROADMAP.md](ROADMAP.md)。
