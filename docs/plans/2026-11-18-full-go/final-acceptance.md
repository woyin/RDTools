# 全量 Go 迁移：最终冻结验收

日期：2026-11-20。**移除遗留 `backend/` 目录且仓库 `0` 个 `.py` 文件后的最终验收全部通过**：Go 20 包真库回归、537/537 路由门禁、前端零 Python 类型生成/构建/328 测试、完整 43 例纯 Go Chromium E2E、真实根镜像（零 Python）、15 项根 compose 容器旅程，以及使用真实 OpenAI 兼容云端模型的端到端容器冒烟均退出 `0`。已分批提交并准备推送线上 CI 验证。

本轮在两路Go修复交付及两处最小E2E修正后冻结源码，依次运行以下检查。冻结前证据不替代本轮结果。

## 1. 最终命令与结果

Go测试前置环境：RDTOOLS_TEST_DATABASE_URL指向rdtools-w1-pg的127.0.0.1:55439/rdtools_w1_test；RDTOOLS_TEST_REDIS_URL=redis://127.0.0.1:32768/0。凭据从现有容器读入进程环境，不打印、不写本文。测试使用独立schema。

| 工作目录与真实命令 | 退出码 | 本轮日志 |
|---|---|---|
| backend-go：`go build ./...` | 0 | /tmp/full-go-frozen-build.log |
| backend-go：`go vet ./...` | 0 | /tmp/full-go-frozen-vet.log |
| backend-go：`go test -count=1 ./...`，真PG+Redis | 0 | /tmp/full-go-frozen-tests.log |
| frontend：`npm run typecheck` | 0 | /tmp/full-go-frozen-fe-typecheck.log |
| frontend：`npm run lint` | 0 | /tmp/full-go-frozen-fe-lint.log |
| frontend：`npm run test` | 0 | /tmp/full-go-frozen-fe-tests.log |
| frontend：完整`npm run test:e2e`，见下节 | 0 | /tmp/full-go-frozen-browser-e2e.log |
| 根目录：`docker build -t rdtools-go:verify .` | 0 | /tmp/full-go-frozen-docker-build.log |
| 镜像内四入口、static及零Python检查 | 0 | /tmp/full-go-frozen-image-inspection.log |
| 根compose启动、完整旅程、down -v | 均0 | /tmp/full-go-frozen-compose-{up,journey,cleanup}.log |

Go有20个包ok，cmd/core-journey无测试文件；build/vet/test串行合计约53秒。Go输出非verbose，不据此声称所有可选测试均无SKIP。前端57个文件、328条测试通过。lint为0 error、1条既有DuplicateWarning.tsx Hook依赖警告。

## 2. 完整43例Chromium E2E

实际命令：

```sh
export E2E_DATABASE_URL="$RDTOOLS_TEST_DATABASE_URL"
export E2E_STATE_DIR=/tmp/rdtools-frozen-go-e2e
cd frontend
npm run test:e2e -- --reporter=list --output=/tmp/rdtools-frozen-go-e2e-artifacts
```

退出0，**43 passed / 0 failed**，进程耗时104秒，Playwright报告1.7分钟。使用Go cmd/e2e-bootstrap、Go迁移和Go API；未启动Python。测试没有删除或跳过，CI保留完整浏览器门禁。真实GitHub Actions执行尚未发生；这里证明本地对应门禁通过。

首轮完整运行曾为30 PASS / 13 FAIL，退出1，日志 /tmp/full-go-final-browser-e2e.log，错误上下文与trace在 /tmp/rdtools-final-go-e2e-artifacts。保留该事实，修复如下：

- AI/草稿10条：非生产stub的部分路径仍调用拒绝stub的真实共享客户端；完善响应和拆分审阅缺少v2 provenance。两路Go修复复用原验证/入库，保留生产拒绝stub。四套件定向13 PASS，报告 /tmp/full-go-e2e-ai-stubs-result.md。
- dark-mode：rank曾只写审计，详情读取的活动缺失。现与rank、审计同事务追加work_item.rank活动。新增rank_pg_test.go验证提交后看板顺序及唯一排序活动。
- default-navigation.spec.ts：历史提交a5a7f6d已从导航移除「知识」，旧E2E未同步。本轮只从CORE_ITEMS删除过时期望；没有改前端导航、Go开关、wiki API或MCP。
- board.spec.ts：乐观排序后立即reload会取消未完成的POST /rank。本轮在拖拽前注册该事项响应等待，断言HTTP200后刷新。原refresh keeps order断言不变。

以上两处E2E修正均纳入本轮全43例验收，不以定向通过冒充整轮通过。

## 3. 最终真实根镜像

实际执行 `docker build -t rdtools-go:verify .`，退出0，约22秒。没有使用替代Dockerfile。

最新本地OCI镜像索引digest及镜像ID：

```text
sha256:537e03472679e8159bdef16878b2e9990b9b225eb1d9d3f915182e61b529471d
```

RepoDigest为 `rdtools-go@sha256:537e03472679e8159bdef16878b2e9990b9b225eb1d9d3f915182e61b529471d`。记录见 /tmp/full-go-frozen-image-digest.log。镜像仅在本机，未推送仓库。

构建环境为已核对的官方Node22.23.3 LTS、Go1.26.10、Alpine3.24.1。Node及Alpine固定官方RepoDigest。早期Docker Hub metadata TLS EOF失败保留在 /tmp/full-go-final-docker-build{,-r2,-r3}.log；未改Docker daemon或全局代理。

镜像内实际检查：

```sh
docker run --rm --entrypoint /bin/sh rdtools-go:verify -ec '
  for name in python python3 uv alembic; do
    if command -v "$name"; then exit 1; fi
  done
  for name in rdtools-server rdtools-migrate rdtools-admin rdtools-mcp; do
    command -v "$name"
  done
  test -f /app/static/index.html
'
```

退出0。运行层没有Node构建环境，不复制backend/。Python absence依据实际容器命令，不只是源码关键词。

## 4. 最终真实根compose旅程与清理

临时env文件权限0600，随机生成数据库密码、JWT和管理员密码。COMPOSE_PROJECT_NAME=rdtools-nopy-verify，RDTOOLS_IMAGE=rdtools-go:verify，RDTOOLS_PORT=18880，RDTOOLS_BUILD_COMMIT=no-python-verify。显式env文件避免读取开发.env；云模型凭据清空。使用全新卷，不占用既有8080/55439。

实际命令（根目录）：

```sh
set -a
source /tmp/rdtools-nopy-verify.env
set +a
export RDTOOLS_VERIFY_ENV_FILE=/tmp/rdtools-nopy-verify.env
docker compose --env-file /tmp/rdtools-nopy-verify.env up -d --no-build --wait --wait-timeout 120
node docs/ops/full-go/verify-compose.mjs
docker compose --env-file /tmp/rdtools-nopy-verify.env down -v
```

三项均退出0，串行总耗时约74秒。执行包装器在旅程失败时也执行down -v，并保留失败退出码。本轮旅程实际打印14项PASS：

1. 空库经Go支持的87个历史修订迁移到head。
2. 镜像内原生Go readiness探针。
3. 前端构建首页HTTP200。
4. /health/version返回no-python-verify。
5. /metrics返回Prometheus exposition。
6. Go管理员CLI通过stdin bootstrap。
7. 管理员JWT登录。
8. 创建项目。
9. 创建事项。
10. 导出匹配revision的任务书。
11. 人工验收证据持久化，同载荷重放得到同一证据ID。
12. AI status；没有把未配置模型冒称真实生成成功。
13. MCP HTTP初始化、会话与103个工具发现。
14. scheduler意图由独立worker执行，daily_snapshot成功状态提交数据库。

清理后按compose project label检查容器、卷、网络，均为空，退出0。证据分别为 /tmp/full-go-frozen-compose-residual-{containers,volumes,networks}.log。既有rdtools-w1-pg与orangecast未删除或重启。临时验证凭据文件在最终验证后删除。

## 5. 交付与清单边界

- 根Dockerfile、compose、CI/CD、container-images及Browser E2E默认链路不安装或调用Python。前端保留Node构建。遗留backend/目录暂留仓库供开发对照，不复制到运行镜像，不作为运行/Compose/CI/E2E依赖。
- API托管./static，后端路径不回退首页。镜像API监听:8000，宿主映射`${RDTOOLS_PORT:-8080}:8000`。RDTOOLS_BUILD_COMMIT及旧postgresql+asyncpg://配置由Go接受。
- 真HTTP参考537项中529项分派，0缺失业务路由；见final-http-dispatch.json。剩余8项是/openapi.json、/docs、/docs/oauth2-redirect、/redoc的GET/HEAD自动文档路由，未实现。
- MCP103/103工具及策略；原生Go历史迁移87/87；报告、Agent、coding和AI automation处理器已注册。注册数量不等于每个外部效果已完成。
- 原生模型协议支持OpenAI/local、Anthropic、Google，本地HTTP适配器与race测试证据在 /tmp/full-go-shared-providers.log；不能替代厂商live。
- workflow和compose YAML解析通过；真实GitHub Actions和正式生产切换未执行。本轮只启动和清理专用验证栈。

## 6. 收官补齐与零 `backend/` 最终验收（2026-11-20 追加）

在完成以下 4 项最终闭环后，将原有未跟踪上传目录 `backend/uploads`（12 MB）备份至持久路径 `~/.local/share/rdtools-legacy-backup/backend-uploads-20261120`，分批提交完整历史基线，随后移除遗留 `backend/` 与全部残余 `.py` 文件（仓库现为 **0 个 `.py` 文件**）：

1. **无项目受管 Agent 与过期租约恢复已闭环**：新增 Go 迁移 `20261120_0041`（总计 **88/88** 历史修订，允许 `execution_jobs.project_id` 为空并保留有 NULL 行时拒降护栏），worker 领取与 `internal/execution/handlers.go` 过期租约恢复均已适配；`TestAgentProjectlessRunPG` 与 `TestAgentProjectlessExpiredLeaseRecoveryPG` 真库通过。
2. **远端 `open_pr` 审批恢复已闭环**：默认仍拒绝 `remote_publish=false` 与任何审批输入篡改（0 外部调用）；显式获批 `remote_publish=true` 且通过发布与产物授权绑定后，经 `internal/outboundhttp.Client` 创建 PR 并落库发布记录与检查点；`TestAgentApprovedRemotePullRequestPG` 与 `TestAgentRoutesApprovalResumePG` 通过。
3. **537/537 路由与零 Python 开发链路**：嵌入 `backend-go/internal/api/openapi.json` 并注册 `GET/HEAD` `/openapi.json`、`/docs`、`/docs/oauth2-redirect`、`/redoc`；`frontend/scripts/generate-api-types.mjs` 改读 Go 侧 `openapi.json`；`task_book` 与 MCP 103 工具测试夹具迁至 Go `testdata/`；`scripts/trial_post_deploy_check.py` 替换为纯 Node `scripts/trial_post_deploy_check.mjs`。
4. **移除 `backend/` 后的无 Python 全量复验与真实模型冒烟**：
   - `test ! -e backend` 且 `rg --files -g '*.py'` 为空：PASS。
   - `bash docs/plans/2026-09-28-jira-replacement/verify-all.sh`（Go build/vet/20 包真库测试 + 537/537 零缺失路由门禁 + 零 Python `npm run generate:api-types` + typecheck/lint/328 tests/build + 43/43 纯 Go Chromium E2E）：退出 `0`（`/tmp/full-go-zero-py-verify-all.log`）。
   - 修正实时模型暴露的 `refinementInstructions` 嵌套约束（避免真实模型将 `reason` 错置到 `suggestions` 顶层），重跑 Go `store`/`api` 定向测试并通过；基于最终源码重建根镜像 `rdtools-go:final`（`sha256:3e0b17c2fff47b94f9e05a2ad8c0ddb5cd0bc6537bc9364885a80fc8666c8ce6`），镜像内零 Python/uv/alembic，根 `compose.yaml` 15 项旅程（含 88 版本迁移与 `/openapi.json`）全 PASS 且清理零残留（`/tmp/full-go-zero-py-compose-journey.log`）。
   - **真实云端模型端到端冒烟**：`RDTOOLS_IMAGE=rdtools-go:final RDTOOLS_AI__OPENAI__MODEL=group/deepseek-v4-1-flash node --env-file=.env docs/ops/full-go/verify-live-ai.mjs` 退出 `0`（`/tmp/full-go-zero-py-live-ai-r4.log`）：无 Python 根镜像内实测 `/api/v1/ai/status`（`configured=true, stub_responses=false`）、真实需求完善草稿与正数 `ai_usage_records` 落库、任务书与人工验收证据重放、真实排期建议与用量落库、MCP HTTP `ai_analyze_requirement` 结构化返回全部 PASS，并完成 `down -v` 零残留清理。（注：仓库根目录 `.env` 中原 `CPA_MODELS` 为旧名 `group/auto-deepseek-v4-1-flash`，网关返回真实 404，Go 正确返回 502；未修改用户 `.env`。）

## 7. 代码复杂度拆解、注释覆盖与静态门禁固化（2026-11-26 追加）

1. **Go 圈复杂度与 GoDoc 门禁（`backend-go/cmd/codecheck`）**：
   - 非迁移业务包（`328` 个非测试 Go 文件）圈复杂度上限压低至 `<= 25`：`cyc > 25` 函数由 **92 个降至 0 个**（最高圈复杂度由 **79** 降至 **25**），同时保持 `internal/migrate/` 88 个历史迁移稳定不动。
   - GoDoc 覆盖率：包文档注释 100% 覆盖（补齐 `cmd/mcp`、`internal/aicomplete`、`internal/mcp`）；导出函数注释由 **36.0%（248/688）** 升至 **100.0%（682/682）**；导出类型注释由 **58.2%（131/225）** 升至 **100.0%（223/223）**；`cyc > 15` 复杂函数未注释数由 **197 个降至 0 个**；总注释行由 **1,347 行（2.1%）** 升至 **2,787 行（4.4%）**。
2. **前端圈复杂度拆解与 ESLint 门禁（`frontend/eslint.config.js`）**：
   - 启用 `complexity: ['error', 20]` 静态门禁；19 个超复杂度文件（23 个超限函数，最高 `RequirementAIPanel` 60、`BacklogPage` 48、`SprintReports` 44）全部拆解至 `<= 20`，并为大页面补充交互边界注释（`0` error，仅保留既有的 `DuplicateWarning.tsx:76` Hook 警告）。
3. **并发迁移锁与启动超时修复**：
   - `backend-go/internal/migrate/engine.go` 将 session advisory lock 从全局单锁改按目标 `schema` 隔离（`public` 保留 `721845731209`，隔离测试 schema 按名称哈希），消除多包并发测试假串行。
   - 放宽 `cmd/e2e-bootstrap` 退出清理超时（`30s`）与 `readiness` 超时（`120s`）、`cmd/server/integrations_test.go` 超时（`90s`）。
4. **重构后冻结全量验收**：
   - `bash docs/plans/2026-09-28-jira-replacement/verify-all.sh`（含 `go run ./cmd/codecheck` `VIOLATIONS=0`、Go build/vet、21 个 Go 包真 PG+Redis 测试全通过、537/537 路由零缺失、前端 `generate:api-types` / `typecheck` / `lint` / 57 文件 328 测试 / `build` 与 **43/43** 纯 Go Chromium E2E）全部退出 `0`（`/tmp/rdtools-refactor-final-verify.log`）。
   - 重建根镜像 `rdtools-go:refactor-check` 并验证零 Python 与 4 个 Go 入口及 `/app/static/index.html` 存在（退出 `0`，`/tmp/rdtools-refactor-docker.log`）。

### 仍明确保留的外部未测边界

- 真实第三方 OAuth 厂商回调、真实 GitHub 远端仓库/PR 外网发布与 Anthropic/Google 原生厂商外网 live 调用未实跑（本地 `httptest` 与 OpenAI 兼容网关 live 已实测）。
- 全部历史提示词文案与错误体细节未逐条穷举对照。
