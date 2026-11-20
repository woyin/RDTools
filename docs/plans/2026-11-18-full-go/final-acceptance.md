# 全量 Go 迁移：最终冻结验收

日期：2026-11-20。**约定的冻结工程验收全部通过**：Go、前端、完整43例Chromium E2E、真实根镜像及独立无Python compose旅程均退出0。仍保留本文列明的功能缺口与外部未测边界；不宣称所有Python行为已完全等效。未提交、未推送。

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

## 6. 如实保留的功能缺口与未测项

内部未完成，不能归类为单纯外部未测：

- 无项目受管Agent启动：execution_jobs.project_id非空和claim JOIN projects限制尚未闭环。
- 远端open_pr审批恢复：remote_publish与产物/授权绑定的恢复链尚未闭环，不绕过审批调用GitHub。
- 上述8条FastAPI自动文档方法路径没有Go等效；全部旧提示词、错误体及模型修复协议未逐项穷举。

外部未测：真实云模型、OAuth厂商、GitHub reconcile/发布成功路径。真实CLI执行与PG产物落账分别有测试，真实CLI→数据库产物→远端发布全链路未单独完成。

历史14组536例diffs0仅适用于当时源码。本轮43例UI、20包Go及无Python容器旅程均已通过，但不据此抹去以上边界或宣称完整功能等效。
