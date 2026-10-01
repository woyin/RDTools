# 执行记录

只追加，不修改已有条目。每个任务至少有一条“实施”记录和一条“验收结论”记录。

## 模板：实施

```markdown
### JR-XXX 实施（第 N 次提交验收）— YYYY-MM-DD

- 提交：`<sha>` <subject>；`<sha>` <subject>
- 做了什么：（两三句话，说明与任务卡的对应关系）
- 与任务卡的偏离：无 / （逐条说明原因）
- 门禁结果：
  - BE：`<命令>` → N passed（任务相关）；全量 N passed
  - TYPE / LINT / MIG / PG / API / FE / E2E / LIVE：`<命令>` → 结果（未运行时写明原因）
- 验收标准对应：
  1. <验收标准原文> → <测试名或复现步骤>
- 范围外发现：无 / （路径 + 问题描述，未修改）
- 需要决策的问题：无 / （问题、选项、建议）
```

## 模板：验收结论

```markdown
### JR-XXX 验收结论 — YYYY-MM-DD

- 结论：accepted / rejected
- 重跑的门禁与结果：
- 问题清单（rejected 时）：
  1. 复现步骤 / 预期结果 / 实际结果
```

---

<!-- 在此之后追加记录 -->

### 规划基线 — 2026-09-28（验收人记录）

- 基线：`1eca95a`（master）。在 `verify-all.sh` 下的实测结果：BE 2793 passed / 19 failed / 106 skipped；BE-COV、COMPILE、TYPE、LINT、API、FE-LINT、FE-TEST（139 passed）、FE-TYPE、FE-BUILD 通过；MIG 失败（迁移 `ad6d0209c56b` 在 SQLite 上执行 `ALTER COLUMN ... DROP DEFAULT`）；PG 90 passed / 9 failed（test_job_dispatch ×2、test_tool_effect_receipts ×7）；E2E 3 passed / 1 failed（main-delivery-chain 找不到 `/粘贴需求/` 占位符）。
- 环境修复：项目目录由 `~/Documents/DevelopmentRepository/RDTools` 搬迁后，`backend/.venv` 中的命令脚本仍指向旧路径，已通过 `uv sync --extra dev --reinstall` 修复。修复后上述失败依旧存在，说明它们是代码回归。
- 处理：新增 JR-P00，由开发 Agent 首先修复。
- PostgreSQL 测试容器：`rdtools-test-pg`，端口 56432（55432 已被既有容器 `rdtools-ai-pg-test` 占用，不要改动该容器）。

### JR-P00 实施（第 1 次提交验收）— 2026-09-29

- 提交：`5cafe18` fix(migrations): keep SQLite on the real chain for legacy-revision tests；`f418731` test(approvals): align FakeAIService signature with usage attribution；`4e76796` test(ai): hold provider mock references across usage wrapping；`77ecda5` test(integrations): CI webhook failures no longer create orphan issues；`faeafc5` test(postgres): bind current approval manifests to manually crafted resume approvals；`2e867b9` fix(agents): catch dispatch unique-violation raised by event autoflush
- 做了什么：按基线失败清单逐类复现、定位引入提交、修根因（详见下）。共六类：MIG 迁移链（产品+测试）、审批替身签名、AI mock 失效、webhook 孤儿 Issue 断言、PG 审批 manifest 适配（测试）、PG 派发并发幂等（产品）。
- 与任务卡的偏离：无。
- 引入提交与根因（每类）：
  1. MIG（`5cafe18`）：`ad6d0209c56b` 在 SQLite 上执行 `ALTER TABLE work_items ALTER COLUMN clarification_questions DROP DEFAULT`（op.alter_column server_default=None），SQLite 不支持 → 空库升级失败。修复：仅非 SQLite 方言执行该 alter_column（模型 default=list 是 Python 侧默认，SQLite 保留 server default 不产生漂移）。同提交改写 `tests/test_ai_decision_metrics_migration.py`（父版本 fa17b30182ce）与 `tests/test_scheduled_job_lineage_migration.py`（父版本 20260928_0001）：二者原先手工 stamp 最小 schema 后 upgrade head，被后续迁移 `batch_alter_table` 反射不存在的表打破（NoSuchTableError: execution_jobs @20260928_0002，引入 `e376d76`；NoSuchTableError: delivery_webhook_events @20260928_0003，引入 `a9f5700`）；真实库在父版本时这两表已存在（`9506556d8ed5`/`8d99f01b3a4d` 创建），故改为真实迁移链 upgrade 到父版本→插夹具→upgrade head→downgrade 断言。
  2. 审批替身（`f418731`）：`e376d76`（用量归因）使 `app/approvals/resume.py:428` 向 AIService 传 `usage_context=AIUsageContext(...)`，测试内 FakeAIService 未跟进签名 → 补 feature/usage_context 参数。
  3. AI mock（`4e76796`）：provider setter 将 AsyncMock 包装成 ContextualAIProvider（hasattr usage_observer 为真），getter 返回包装对象，其 chat_completion 是普通方法，`service.provider.chat_completion.return_value` 赋值到方法对象上无效 → 测试持有 mock 引用后再赋值。
  4. webhook 孤儿 Issue（`77ecda5`）：`06c9102` 有意将 CI 失败建 Issue 移入托管交付流（`_upsert_ci_failure_issue` 仅当 check 绑定 DeliveryPublicationIntent 且 artifact.work_item_id 存在、head_sha 匹配时建，`app/delivery/verification.py:465`）；同提交已改姊妹测试但漏改本用例 → 改名并断言不建孤儿 Issue（1→0）。
  5. PG 审批 manifest（`faeafc5`）：`21511c9` 使 resume_agent_run 经 `_approval_manifest_is_current` 强校验 manifest（缺失→`_mark_failed("approval_binding_mismatch")` 提前返回），漏适配 `tests/postgres/test_tool_effect_receipts.py` 两处手工 ApprovalRequest → 按产品 decide 流程补 `approved_manifest(build_approval_manifest(...), approver_id, decided_at)` 后写 canonical_json/hash（仅 build 不够：approved_by/approved_at 为 None 仍 mismatch）。
  6. PG 派发并发（`2e867b9`，产品缺陷）：`5c45188` 引入 durable 派发时，并发同 operation_id 的败者应在 commit 处捕获 IntegrityError→回滚→返回胜者 run；但 `start_run_background` 中 `append_run_event`（seq 查询触发 autoflush）先于受保护块 flush 了 pending ExecutionJob，UniqueViolationError 在 `except IntegrityError` 之前抛出 → 把 append_run_event 移入 try 块（回滚连带撤掉 queued 事件，语义一致）。
- E2E `main-delivery-chain`：基线失败为第 5、6 类后端缺陷的下游症状（审批/派发链路中断），后端修复后未改任何前端代码或 E2E 断言即通过；`/粘贴需求/` 占位符在 `frontend/src/pages/WorkItems.tsx:367` 一直存在。
- 门禁结果：
  - BE：`uv run --extra dev pytest`（backend，全量）→ 2812 passed / 106 skipped（基线 19 failed 清零）
  - PG：`RDTOOLS_TEST_POSTGRES_URL=...56432/rdtools_test pytest tests/postgres/` → 99 passed（基线 9 failed 清零）
  - MIG：空库 alembic upgrade head→check→downgrade -1→upgrade 全过；22 个迁移测试 passed（4 skipped）
  - E2E：`npx playwright test` → 4 passed
  - 全门禁：`bash docs/plans/2026-09-28-jira-replacement/verify-all.sh` → 13/13 PASS（BE、BE-COV、COMPILE、TYPE、LINT、MIG、PG、API、FE-LINT、FE-TEST、FE-TYPE、FE-BUILD、E2E）
- 验收标准对应：
  1. verify-all.sh 全部门禁通过（含 PG 实际执行、E2E）→ 13/13 PASS
  2. 每类失败都在执行记录中写明引入提交与根因 → 见上"引入提交与根因"
  3. 没有删除、跳过或 xfail 任何测试 → 未删/跳/xfail 任何用例；改动的 4 个测试文件均有引入提交证据（77ecda5/faeafc5/f418731/4e76796/5cafe18）
  4. PostgreSQL 上迁移后的 schema 与修复前一致 → alembic check 通过（SQLite 保留的 server default 因未启用 compare_server_default 不参与比对）
- 范围外发现：无。
- 需要决策的问题：无。

### JR-A01 实施（第 1 次提交验收）— 2026-09-29

- 提交：`2de01f7` fix(config): load model settings from dotenv with CPA aliases
- 做了什么：新增纯函数模块 `backend/app/core/model_env.py` 统一解析模型环境（进程环境 > backend/.env > 仓库根 .env；同来源内 RDTOOLS_AI__PROVIDERS__OPENAI__* 优先于 CPA_* 别名；路径锚定 config.py 不依赖 cwd）。Settings 增加 ModelEnvSettingsSource（位于 env 与 yaml 之间）；evals/config.py 删除重复规则改调共享模块；tests/conftest.py 设 RDTOOLS_DOTENV_DISABLED=1；更新 backend/README.md、docs/deployment.md、.env.example。
- 与任务卡的偏离：无。
- 门禁结果：
  - BE：`uv run --frozen --extra dev pytest`（全量）→ 2820 passed / 106 skipped（新增 tests/test_model_env.py 8 个用例：优先级矩阵、多模型报错、路径锚定、pytest 隔离、Settings 集成、evals 等价性）
  - TYPE：`uv run pyright app scripts` → 0 errors；LINT：`uv run ruff check app scripts` → passed
  - DOC：backend/README.md（解析优先级 + pytest 离线说明）、docs/deployment.md（Compose 传进程环境不变 + 本地读取顺序）、.env.example 注释；architecture.md/api-reference.md 无需变更（其中未描述 dotenv 细节）
  - MIG/PG/API/FE/E2E 未运行：本任务无模型/接口/前端改动（全量 BE 含全部迁移与 PG 契约测试）
- 验收标准对应：
  1. backend/ 下 `uv run python -c '...print(bool(p.api_key), p.model)'` → `True cline-pass/deepseek-v4.1-flash`（与 .env CPA_MODELS 一致，实测）
  2. 进程环境覆盖 .env；原生变量覆盖 CPA 别名 → test_resolution_priority_matrix_env_beats_file_native_beats_alias
  3. 多模型 CPA_MODELS 可操作报错且不含密钥 → test_multi_model_cpa_models_is_actionable_and_never_leaks_the_key（含 Settings 构造时抛 ModelEnvError）
  4. pytest 全量不读开发者 .env → test_dotenv_disabled_switch_ignores_developer_env_files（放置假 key .env 后 Settings 仍空 key；conftest 在任何 Settings 构造前设 RDTOOLS_DOTENV_DISABLED=1）
  5. compose.yaml 行为不变（CPA_* 经进程环境传入，env 源优先级最高）；evals 加载结果与改动前一致 → test_load_model_config_results_match_the_previous_implementation + test_live_evals.py 全过
- 范围外发现：无。
- 需要决策的问题：无。

### JR-A02 实施（第 1 次提交验收）— 2026-09-29

- 提交：`e465078` feat(ai): expose provider status and fail visibly when unconfigured
- 做了什么：
  - 新增 `GET /api/v1/ai/status`（backend/app/ai/status.py + schemas.AIStatusResponse）：返回 configured/provider/model/api_host/embedding{available,mode,model}/stub_responses，绝不返回 key。configured 判定：stub_responses 或 openai/anthropic/google 配置了 api_key 或 local 配置了 api_base（Ollama 无需 key，自主决策）。embedding.available 仅 openai + 非 stub 时为真（仅 OpenAIProvider 实现 embedding）。
  - 未配置时所有 /ai/* 返回 503 {"code":"ai_not_configured"}：require_ai_configured() router 级守卫；/status 放独立 router 绕过守卫。
  - 空响应 502：providers/base.py 新增 AIEmptyResponseError，ContextualAIProvider.chat_completion 空内容守卫 + openai_provider 无 choices/空 content 抛出；main.py exception handler → 502 {"code":"ai_empty_response"}；po_agent 对 AIEmptyResponseError 显式上抛（不回退启发式、不落 AI Draft）。
  - 前端：新增 useAIStatus hook（src/hooks/useAIStatus.ts，含 AI_UNCONFIGURED_REASON 中文原因）；AIAssistTextarea 按钮禁用 + title + role="note" 提示；MainLayout 管理员顶部 amber 提示条（role="alert"）。
- 与任务卡的偏离：无。
- 门禁结果：
  - BE：全量 `uv run --frozen --extra dev pytest` → 2826 passed / 106 skipped（新增 tests/test_ai_status.py 6 用例：状态无密钥、未配置状态、stub=configured、503 不触达 get_provider、502 ai_empty_response、intake/drafts 502 且 AIDraft 表为空）
  - TYPE：`uv run pyright app scripts` → 0 errors；LINT：`uv run ruff check app scripts` → passed
  - API：`npm run generate:api-types` → schema.d.ts 已更新（含 AIStatusResponse）
  - FE：vitest 144 passed（新增 useAIStatus.test.jsx 3 用例 + AIAssistTextarea 未配置禁用/配置恢复 2 用例）、eslint/tsc/vite build 全过
  - DOC：docs/api-reference.md AI Assistant 节新增 Status 表 + 503/502 说明
- 验收标准对应：
  1. 未配置时 503 且不向上游发请求 → test_ai_status.py（patch app.ai.service.get_provider 为 forbidden，断言不被调用）
  2. 空响应 502 且无 AI Draft → test_ai_status.py 的 502 用例 + intake/drafts 后断言 AIDraft 表为空
  3. 状态 JSON 无密钥 → test_ai_status.py 用 json.dumps 断言不含 key 值与 "api_key" 字样
  4. 前端禁用态 + 配置后恢复 → AIAssistTextarea.test.jsx 两个新用例（configured:false 禁用+提示；configured:true 可用且无 note）
- 自主决策：local provider 以 api_base 判 configured（Ollama 不需要 key）；503/502 响应体采用扁平 {"code","message"}（沿仓库既有约定）；/status 挂独立 status_router 以绕过全局守卫；tests/conftest.py 增加 autouse fixture 对抗个别测试 get_settings.cache_clear() 重置 stub_responses。
- 范围外发现：无。
- 需要决策的问题：无。

### JR-A03 实施（第 1 次提交验收）— 2026-09-29

- 提交：`da5b161` fix(search): make embeddings configurable with explicit keyword fallback
- 做了什么：
  - 新增 `ai.embedding` 配置（backend/app/core/config.py：EmbeddingConfig：enabled=True / model="" / circuit_breaker_minutes=10）。model 为空（默认）时 EmbeddingService._ensure_usable() 抛 NotImplementedError，不发起任何 embedding 网络请求，检索走现有关键词回退。
  - 熔断：EmbeddingService 类级 `_circuit_open_until`（服务每请求实例化，熔断必须跨实例存活）；上游调用失败 → 熔断 circuit_breaker_minutes 分钟 + 一次 warning 日志（"Embedding 调用失败，熔断 N 分钟内不再请求上游"）；开放期内调用直接 NotImplementedError（零网络请求）。
  - openai_provider.embedding 移除硬编码 "text-embedding-3-small"：model 由 kwargs 或 settings.ai.embedding.model 提供，两者皆空抛 ValueError（服务层有门禁，正常不会触达）。
  - 检索模式字段：SearchResponse 新增 retrieval_mode: keyword|hybrid；_semantic_search/_hybrid_search 返回 (results, retrieval_mode)，embedding 排序实际生效 → hybrid，否则 keyword；global_search 返回三元组；router 透传。
  - /ai/status embedding 段改由 ai.embedding 配置推导（available = configured 且非 stub 且 provider 支持 embedding 且 enabled 且 model 非空；model 字段回显配置值）；删除 EMBEDDING_MODEL 常量。
  - evals/retrieval/runner.py:288 适配 global_search 三元组解包。
- 与任务卡的偏离：无（任务卡"搜索与查重响应带 retrieval_mode"——查重路径与搜索共用 EmbeddingService/检索排序，retrieval_mode 落在 SearchResponse；自主决策记录如下）。
- 自主决策：任务卡规定 retrieval_mode 取值仅 keyword|hybrid；semantic 搜索类型在 embedding 生效时也报 hybrid（语义排序与混合同为 embedding 增强检索，为遵守字段约束）；测试适配均有证据——test_embedding_service.py/test_ai_usage_observation.py 4+1 处失败系契约变更（embedding 由默认硬编码改为默认关闭），按新配置面 monkeypatch settings.ai.embedding.model，未放宽任何断言。
- 门禁结果：
  - BE：全量 `uv run --frozen --extra dev pytest` → 2829 passed / 106 skipped（新增：keyword 模式报 retrieval_mode=keyword、未配置不发送任何请求且报 keyword（ForbiddenProvider 断言零调用）、404 型失败模型 20 次连续搜索 ≤1 次上游请求且全程 keyword、hybrid 生效时报 hybrid；扩充 test_ai_status.py 回显 embedding.model）
  - TYPE：pyright app scripts → 0 errors；LINT：ruff check app scripts evals → passed
  - API：npm run generate:api-types → schema.d.ts 更新（SearchResponse.retrieval_mode）
  - 检索基线（验收#3）：`uv run --frozen python -m evals.retrieval.runner` → keyword/hybrid mean recall@k 均 0.75，body_only/project_isolation/versioned_wiki_body 1.0、zh_synonym 0.0、no_result_accuracy 1.0、citation identity/version 1.0、permission_leaks 0，与 docs/verification/retrieval-baseline-2026-09-28.md 完全一致；external_model_calls=0
- 验收标准对应：
  1. 当前网关配置（无 embedding 模型）→ test_unconfigured_embedding_never_sends_a_request_and_reports_keyword：retrieval_mode=keyword 且 ForbiddenProvider.calls == 0
  2. 配置 404 embedding 模型 → test_failing_embedding_model_trips_circuit_breaker_after_one_request：20 次连续搜索 FailingProvider.calls <= 1
  3. 检索基线不低于基线文档 → 实测指标逐项相等（见上）
- 范围外发现：无。
- 需要决策的问题：无。

### JR-A04 实施（第 1 次提交验收）— 2026-09-29
- 提交：40dd782（test(ai): add live smoke baseline for configured model；backend/evals/smoke/__init__.py、backend/evals/smoke/ai_smoke.py、docs/verification/2026-09-29-ai-smoke.md，纯新增 3 文件 +420）
- 实施：
  - evals/smoke/ai_smoke.py：进程内 ASGI 启动真实应用（RDTOOLS_DATABASE__URL 指向一次性 SQLite 文件，必须在 import app.* 之前设置，因 app.core.database 在模块导入时读取 Settings）；resolve_model_env()（进程环境 > backend/.env > 仓库 .env，JR-A01 解析）判凭据——全部缺失 → 打印 SKIP、exit 0（CI 无凭据不受影响）；不完整 → 报错 exit 1；多模型未指定 --model → 报错提示 --model。
  - 四条路径（dependency_overrides[get_current_user] 绕过登录流，直建 user+project）：POST /api/v1/ai/chat（content 非空）、POST /api/v1/ai/stream（SSE data: {"content":...} 分片解析 + [DONE]，拼接非空）、POST /api/v1/work-items/intake/drafts（201 + id + payload 为结构化 dict）、POST /api/v1/ai/daily-report（200 + 非空 dict——generate_daily_report 返回 _parse_json 结果，解析失败回退 {"raw_response":...}，因此合法结构=非空 dict）。
  - 用量账本断言：查询 ai_usage_records，要求 ≥1 条且全部记录 model == 配置模型（验收#3，非默认 gpt-5.4）。
  - 报告 docs/verification/2026-09-29-ai-smoke.md：路径/HTTP/延迟/结构合法/账本明细（task_type、model、tokens、latency）；不含密钥、提示词与输出原文；临时 SQLite 运行后销毁。
- 验收标准对应：
  1. 有 .env 机器全过且报告已提交：LIVE 实跑 4/4 路径 PASS（chat 2557ms、stream 1813ms/27 分片、drafts 12872ms、daily-report 4361ms），报告已随 40dd782 提交
  2. CI 无凭据跳过：env 清空 CPA_* + RDTOOLS_DOTENV_DISABLED=1 → "SKIP: 未检测到模型凭据" 且 exit=0
  3. 账本 model == 配置模型：4 条记录均为 cline-pass/deepseek-v4.1-flash（=CPA_MODELS），无 gpt-5.4
- 自主决策：/ai/summarize 未实现（前端 aiApi.summarize 指向不存在端点），任务卡允许"未实现则用现有 summary 相关接口"→ 选 POST /ai/daily-report（router:392，DailyReportRequest{date?}，走 provider.chat_completion + _parse_json 完整链路）；daily-report 合法结构判定为非空 dict 而非 content 字段（该端点返回结构化 JSON 而非 AIResponse）。
- 门禁结果：BE 全量 2829 passed / 106 skipped；pyright evals/smoke 0 errors；ruff passed；LIVE 实跑 PASS（上）；报告无密钥（上）。
- 范围外发现：前端 aiApi.summarize 指向不存在的 POST /ai/summarize 端点（调用会 404），记入范围外发现，未修改。
- 需要决策的问题：无。

## JR-B01 实施记录（2026-09-28）

- 提交：21054ca「Task: JR-B01 / feat(nav): focus navigation on core modules behind feature flags」（16 文件 +586/-74）。
- 后端：app/core/config.py 新增 FeaturesConfig（14 个模块 bool 全默认 False：insights、repos、traceability、gantt、lean_kanban、ai_agent、ai_sdlc、five_whys、value_map、pm_assessment、processes、defect_analysis、custom_dashboard、metrics），RDTOOLS_FEATURES__<MODULE>=true 开启；新增 app/features/router.py 挂 GET /api/v1/features（需登录，返回 {module: bool}）。后端路由不删除。
- 前端：navigationGroups 抽到 src/lib/navigation.js（icon 改字符串 key + module key），filterNavigation() 按 features 过滤（flag===false 才剔除，null/加载中保留）；MainLayout 用 useFeatures() 过滤侧边栏（iconMap 映射回 lucide 组件）；App.jsx 新增 FeatureGate/ModuleDisabled，14 个可选模块路由保留但渲染「模块未启用」页（提示 RDTOOLS_FEATURES__*）。
- 测试：backend/tests/test_features.py 4 用例（默认全 False/全 bool/insights=True 生效/未认证 401）；vitest 新增 src/__tests__/lib/navigation.test.js（7 用例：14 模块矩阵、隐藏/核心保留、开启恢复、null 保留、undefined flag 保留、空组剔除）+ FeatureGate.test.jsx（3 用例）；E2E frontend/e2e/default-navigation.spec.ts（默认导航快照：核心项可见、隐藏项不可见；直接访问 /insights 显示「模块未启用」）。
- 门禁：BE 全量 2833 passed/106 skipped；pyright 0 errors；ruff passed；generate:api-types 无漂移；vitest 154 passed（28 文件）；eslint/tsc/build 过；E2E 6 passed。
- E2E 修复（自主决策）：新增 spec 后套件请求量超过 api_default 限流桶（120 req/60s/IP），main-delivery-chain 的 POST /test-runs 被限流（HTTPException 429 在 BaseHTTPMiddleware 中抛出未转为 429 响应，落到 ServerErrorMiddleware 变 500）。处理：playwright.config.ts 给一次性 E2E 栈加 RDTOOLS_DISABLE_RATE_LIMITING=1（中间件 docstring 本身声明"Automatically disabled during test execution"，与既有 PYTEST_CURRENT_TEST 逻辑意图一致）。
- 自主决策：① 任务卡隐藏清单外的管理项（组织/权限矩阵/工作流规则/自动化规则/通知集成/Issue管理/迭代报告/集成管理）保守保留可见；② metrics 开关同时管理 /metrics 与 /metrics/ai-efficiency；③ E2E 栈禁用限流（见上）。
- 范围外发现：RateLimitMiddleware 在 BaseHTTPMiddleware.dispatch 中抛 HTTPException 会绕过 FastAPI 异常处理器，客户端收到 500 而非 429（backend/app/core/rate_limit_middleware.py:62 → app/core/rate_limiter.py:87）。
- 教训：本仓库集合路由必须 @router.get("/")（TrailingSlashMiddleware 会给单段 /api/v1/<resource> 追加尾斜杠，空路径注册会 404）。

## JR-M01 实施记录（2026-09-29）

- 提交：14e2501「Task: JR-M01 / feat(work-items): allocate project-scoped keys atomically」（19 文件 +802/-13；首次提交 CONTEXT.md，包含 ADR-0014 定位描述更新 + Work Item Key 术语）。
- 模型：work_items.number（Integer nullable，unique(project_id, number)）；projects.next_work_item_number（Integer default 1）；新表 work_item_key_aliases（key 全局唯一索引、work_item_id FK ondelete CASCADE）；WorkItem.key/canonical_key 为 property（number/project_id 非空且 project 已加载时返回 f"{project.key}-{number}"，选 property 而非反范式列：selectin lazy 加载后无需额外查询）。
- 分配：app/work_items/keys.py allocate_work_item_number = UPDATE projects SET next=next+1 RETURNING，返回 scalar_one()-1；创建（commands.create_work_item）、intake persist_one/persist_import（批量循环分配）接线在同一事务。
- 移动：commands.update_work_item 项目变更时 _rekey_for_project_move——旧 key 写别名、number 清空、目标项目重新分配；project_id 字段写入同事务。
- API：GET /work-items/by-key/{key}（声明在 /{work_item_id} 之前，resolve_work_item_key 先 canonical 后 alias，ensure_work_item_access 复用权限）；WorkItemResponse 增加 key/canonical_key/number。projects PUT 支持改 key（ProjectUpdate 增加 key 字段）：有事项 409「项目已有事项，禁止修改 key」；无事项允许但查重 409「项目 key 已存在」。
- 搜索：_search_work_items 对 PROJ-N 形状查询追加 and_(number==n, project.key==head) 与别名表 in_ 条件。
- 迁移 20260928_0009：加列（projects 列带 server_default "1"）→ Python 回填（每项目按 created_at,id 排 1..n、计数器=n+1）→ batch create_unique_constraint（SQLite 兼容）→ 建别名表（key 用 unique index 与模型一致——首版用命名 UniqueConstraint 导致 alembic check 报漂移，已修正）。
- 测试：tests/test_work_item_keys.py 8 用例（顺序编号/by-key/404/移动别名/409/空项目可改名/无项目 key 空/搜索精确 key）；tests/test_work_item_keys_migration.py 1 用例（真实迁移链 PARENT_REVISION=20260928_0008 → 种子乱序数据 → 断言回填顺序与计数器 → downgrade 干净；b1/b2 同 created_at 由 id 决胜、断言为集合相等）；tests/postgres/test_work_item_key_concurrency.py（50 并发 asyncio → 1..50 无重复无空号）。
- 门禁：BE 全量 2842 passed/107 skipped（107=106+新 PG 测试在无容器时的常规 skip）；PG 全量 100 passed；pyright app scripts evals 0 errors；ruff passed（顺手清了 tests/test_ai_status.py 的 F401）；MIG upgrade/check/downgrade/upgrade 干净；generate:api-types 已更新；api-reference.md 增 by-key 行。
- 适配（断言未放宽）：tests/postgres/test_migrations.py::test_ai_draft_receipts_are_backfilled_from_the_legacy_table 的 Project 种子改为父版本 era 最小列裸 SQL 插入（模型新增 next_work_item_number 后 ORM 写入会撞 UndefinedColumnError；users 用 ORM 仍兼容），迁移后断言不变。
- 教训：①alembic check 对「unique=True + index=True」模型列期望 unique index 而非命名 UniqueConstraint；②测试本地复现迁移须用 RDTOOLS_DATABASE__URL（verify-all 同款），DATABASE_URL 不被 alembic 读取，会误打真实开发库。
- 自主决策：①canonical_key 与 key 相同（本阶段无独立 canonical 概念，别名解析响应统一报当前 key）；②项目 key 改名无事项时校验全局唯一；③ProjectUpdate 增加 key 字段（任务卡要求"无项目事项 key 可改"，原 schema 无 key 字段导致静默丢弃）。
- 范围外发现：无。
- 需要决策的问题：无。

## JR-M02 实施记录（2026-09-29）

- 提交：2520da7「Task: JR-M02 / feat(work-items): add epic/story/subtask hierarchy rules」（13 文件 +600/-12）。
- 模型：WorkItemType 增加 epic / story / subtask（列存 String(50)，无 DB 枚举，无需 schema 变更）。
- 校验：新增 backend/app/work_items/hierarchy.py validate_type_hierarchy——epic 不得有父事项；subtask 必须有父事项且父事项不能是 subtask 或 epic；其余类型父级为空或为 epic；环检测沿父链上溯（遇 work_item_id 抛 422「父子层级不能成环」，遇已访问节点 break 不恶化存量环）。存在性/自父/同项目校验仍由 ensure_work_item_associations 承担。接线：commands.create_work_item（associations 后）与 commands.update_work_item（"type"或"parent_id" in update_data 时用 effective 值重校验——单改类型或单移父均覆盖）。
- 迁移 20260928_0010（down_revision=20260928_0009）：upgrade 无 schema 变更，扫描全表输出 [work-item-hierarchy] 前缀报告（违规 id/title/原因 + 成环链 + 总结行），不修改数据、不阻断；downgrade UPDATE type='task' WHERE type IN ('epic','story','subtask')（任务卡要求的回滚步骤）。
- 产品适配：app/ai_sdlc/service.py 采纳路径原生成 requirement 父子树违反新规则 → 按树深度映射类型（深度 0=epic、1=story、≥2=subtask；epic→story→subtask 之外的更深链会被写入校验拒绝）。
- 前端：WorkItems.tsx typeLabels 加 epic=Epic/story=故事/subtask=子任务 + 新 TypeBadge 组件（typeIcons 全类型 lucide 图标，看板/列表/详情徽标均渲染图标）+ 类型筛选加三项；IntakeDraftReview.tsx 类型下拉加三项。
- 测试：tests/test_work_item_hierarchy.py 7 用例；tests/test_work_item_hierarchy_migration.py 1 用例（种子 8 条含嵌套 epic/孤儿 subtask/subtask 套 subtask/非 epic 父/成环 → upgrade 返回 0 且报告含全部违规 id → downgrade 后新类型折回 task → 可再次 upgrade）；适配 tests/mcp_server_tests/test_work_items_tools.py（父事项 item_type="epic"）、tests/test_bulk_operations_api.py（children 用例父改 epic；tree 用例改 epic→story→subtask 链），断言未放宽。
- 门禁：BE 全量 2850 passed/107 skipped；pyright app scripts evals 0 errors；ruff passed；alembic upgrade head + check 干净（迁移链含 0010）；generate:api-types 已更新；vitest 154 passed；eslint/tsc/build 通过。
- 自主决策：①ai_sdlc 采纳路径按树深度映射事项类型（任务卡未指定容器类型语义，epic/story/subtask 是规则设计的自然容器映射；深度>2 的链本就不满足规则，由写入校验显式拒绝）；②epic 改类型/移父仅校验事项自身 (type, parent)，不级联校验后代（任务卡只要求"修改类型或父级时同样校验"，级联属范围外）；③环检测防守纵深在当前规则下 API 不可达（合规写入无法成环），以单测直接构造 legacy 状态覆盖。
- 范围外发现：无。
- 需要决策的问题：无。

## JR-M03 实施记录（2026-09-29）

- 提交：a71ac40「Task: JR-M03 / feat(work-items): add story points, resolution and labels」（19 文件 +1117/-13）。
- 模型：WorkItem 加 story_points（Float nullable，API 层 ge=0 校验）与 resolution（String(30) nullable，WorkItemResolution 枚举 done/wont_do/duplicate/cannot_reproduce/obsolete）；新表 labels（project_id FK ondelete CASCADE、name、name_lower 存储列实现项目内大小写不敏感唯一 uq_labels_project_name_lower——选存储列而非函数索引保证 Alembic batch 可移植）与 work_item_labels（复合主键，均 ondelete CASCADE）；WorkItem.labels relationship secondary lazy=selectin；tags 标注 deprecated 保留一版。
- resolution 语义：单一写边界 app/work_items/status.py change_work_item_status 的 Core UPDATE 里——进入 done 类（DONE_CLASS_STATUSES={done,closed}，W01 切分类）且无显式值 → "done"；离开 done 类 → None 并同步 identity-mapped 实例。commands.create_work_item 创建即 done 类同样默认；update_work_item 里 status_changed 且离开 done 类时丢弃显式 resolution（update_data.pop）。显式 resolution 在进入 done 时经 field_changes ride-along 胜出自动默认值。
- 标签服务：app/work_items/labels.py——parse_tag_tokens（TAG_SPLIT_RE=[,;，；\n]+ 分隔、strip、滤空、含":"的托管结构化标签跳过、大小写去重首 casing 胜出）、get_or_create_label（(project_id,name_lower) 查、IntegrityError 回读赢家）、apply_labels（replace-all：work_item.labels=labels+flush；无项目事项忽略）。接线：create/update pop("labels") 后 apply（update 早退条件加 labels_input is None；audit changed_fields 并入 labels）。
- 筛选：GET /work-items?labels=（逗号分隔、命中任一、大小写不敏感），queries.list_work_items_query → access.visible_work_items_query → router 全链透传（WorkItem.labels.any(Label.name_lower.in_(names))）。
- 迁移 20260928_0011：加两列 + 两表 + ix_labels_project_id；tags 回填（每项目 get-or-create，str(uuid.uuid4()) 兼容 SQLite CHAR(32) hex 与 PG 原生 UUID）；[work-item-labels] 报告（扫描 N 条、M 条生成标签、托管标签留 tags、tags 未删除）；downgrade 反向删表删列，tags 可恢复。
- 测试：tests/test_work_item_planning_fields.py 9 用例（负数 422 create+update、0/2.5 接受、进 done 默认、显式胜出、离开清空、显式被丢弃、done→closed 保留、创建即 done 默认）；tests/test_labels.py 8 用例（创建持久化、大小写去重、replace-all、无项目忽略、跨项目同名独立、按标签筛选、ANY 匹配大小写不敏感、空条目跳过）；tests/test_labels_migration.py 1 用例（PARENT_REVISION=20260928_0010 种子逗号/空格/中文分隔/大小写重复/托管 key:value/无 tags 六类 → 断言标签集合与关联无丢失、托管标签留 tags、downgrade 删表删列且 tags 可恢复、可再 upgrade）。
- 适配（证据：新 selectin relationship 增加固定查询）：tests/test_work_item_status_use_case.py N+1 守卫 12→14，守卫不变量（不随事项数增长）不变。
- 门禁：BE 全量 2867 passed/107 skipped→修守卫后 2868 passed；pyright app scripts evals 0 errors（_labels_to_names 补 list/tuple isinstance 窄化）；ruff passed；MIG upgrade/check 干净；generate:api-types 已更新；vitest 154 passed；eslint/tsc/build 通过。
- 前端：WorkItems.tsx Detail 面板加 key 与标签徽标展示 + 新 PlanningFields 组件（故事点 number input ≥0、解决结果 select、标签逗号分隔 input，data-testid=story-points-input/resolution-select/labels-input/planning-save）；保存经 expected_revision CAS，只发送变更字段（避免未编辑 resolution 时把 done 项的自动默认清掉），409/422/网络错误中文提示；WorkItem 类型补 story_points/resolution/labels/number/key。
- 文档：CONTEXT.md 加 Label（标签）与 Resolution（解决结果）术语；api-reference.md GET /work-items 行注明 labels 筛选。
- 教训：①ALLOWED_TRANSITIONS 中 done 只能→closed、closed 终态，测「离开 done 类」必须种项目级 WorkflowTransition（done→in_progress，ensure_configured_status_transition 按 pair 命中后回退固定表）；②Python sorted() 中文按码点（'后'U+540E<'基'U+57FA），中文断言用 set 比较。
- 自主决策：①大小写不敏感唯一用 name_lower 存储列而非 lower() 函数索引（Alembic batch/SQLite 可移植）；②托管结构化标签（key:value，value_maps/requirements 服务写入的元数据）不迁移进 labels，保留在 tags 列——它们不是用户分类标签，数据未丢失（tags 不删）；③离开 done 类的显式 resolution 直接丢弃而非 422（任务卡只说"清空"，丢弃是清空的保守实现）；④labels 为 project 必选上下文，无项目事项传 labels 静默忽略；⑤N+1 守卫上调 2（见适配）。
- 范围外发现：无。
- 需要决策的问题：无。

## JR-M04 实施记录（2026-09-29）

- 提交：1cb5bb5「Task: JR-M04 / feat(work-items): order backlog with fractional rank」（13 文件 +1205/-2）。
- 纯函数模块 backend/app/work_items/ranking.py：RANK_ALPHABET=base62（0-9A-Za-z）、RANK_MAX_LENGTH=64；increment（''→'0'，rstrip MAX 后进位，全 MAX 追加 MIN：'az'→'b'、'zz'→'zz0'）；decrement（最小长度严格前驱，无 MAX 填充：'b0'→'a'、'00'→'0'、'0'→''）；midpoint(before, after)（开放端可 None；逐位取值，无空间或超长 raise ValueError）；head_rank（'0' 前无空间 raise，调用方重平衡重试）；backfill_rank_at(i)（6 字符定宽）；needs_rebalance。
- 模型：WorkItem.rank（String(64)，PostgreSQL COLLATE "C" variant，nullable；NULL=无项目/范围外创建）+ Index ix_work_items_project_rank + UniqueConstraint uq_work_item_project_rank（并发占同一空隙 → IntegrityError → 409，而非静默重复）。
- 迁移 20260928_0012（down_revision=20260928_0011）：加列（with_variant C collation）→ 按 (project_id, created_at, id) 回填定宽 rank → 建索引 → 唯一约束；downgrade 反向删除。
- API：POST /work-items/{work_item_id}/rank（WorkItemRankRequest{before_id|after_id 二选一、expected_revision}）；CAS update where revision==guard，IntegrityError→rollback+409、CAS miss→409；双锚/无锚/无项目/跨项目锚 → 422、未知锚 → 404；audit action="work_item.rank"。
- 重平衡：rank 写入路径同步触发（任务卡"后台任务"取保守实现：避免无人管理的后台协程，重平衡为同请求内两遍写，'~' 临时前缀避开唯一约束中间态）——自主决策。_compute_rank 每轮按 anchor_id 从 DB 重读 anchor rank（identity map 在重平衡后陈旧），midpoint 失败 → 重平衡 → 重试一次；anchor rank=NULL（范围外创建点）→ 先重平衡再算——自主决策。
- 创建接线：create_work_item 与 intake.persist_one 尾插 assign_backlog_tail_rank；persist_import 用 assign_backlog_tail_ranks 批量版（一次读 max(rank)、内存递增——pending 行未 flush，逐项 max 会全部得到 '0' 撞唯一约束）；批量导入保持输入顺序、单次 flush 不变。范围外创建点 rank 留 NULL 落队尾（排序 NULLS LAST）——自主决策。
- 测试：tests/test_ranking.py 16 用例（纯函数邻居/边界/非法输入、random.Random(20260928) 2000 次随机插入属性测试：保序、无重复、长度 ≤64、ValueError→重平衡重试、API 全错误路径、SQLite ORDER BY rank == Python sorted）；tests/postgres/test_rank_concurrency.py 3 用例（11 事项并发 before 同一锚无意外失败、rank 无重复且有序；20 并发创建（经 allocate_work_item_number 项目行锁串行化）尾部 rank 无重复；COLLATE "C" 下 ORDER BY rank == Python sorted 含大小写混合样本）；tests/test_rank_migration.py 1 用例（PARENT_REVISION=20260928_0011 真实迁移链 → 两项目乱序 created_at 回填顺序正确 → downgrade 删列删索引数据保留 → 再 upgrade 重新回填）。
- 门禁：BE 全量 2885 passed/110 skipped；PG 全量 103 passed；pyright app 0 errors；ruff passed；MIG 空库 upgrade head + check 干净；generate:api-types 已更新（schema.d.ts +69）。
- 文档：CONTEXT.md 加 Backlog Rank（排序键）术语；api-reference.md 加 POST /work-items/{id}/rank 行。
- 教训：①decrement 不能用 MAX 填充（'azz' 非最小前驱）；②head_rank('0') 无空间必须 raise 交服务层重平衡，否则产生空串 rank 且第二次头插错序；③重平衡重写全项目 rank，重试必须按 anchor_id 重读而非复用旧值；④批量导入的 pending 行未 flush，逐项 max(rank) 查询会全部得到相同尾 rank；⑤rebalance 第二遍 UPDATE 后 select 单列再解包两值会报 not enough values to unpack；⑥rank 端点测试断言要用 GET 重读新鲜 rank（重平衡会改写全部 rank，创建时捕获的是陈旧值）；⑦PG 迁移测试种 work_items 需含 type/status/priority/reporter_id（NOT NULL）。
- 自主决策：①"后台任务重排"实现为写路径同步重平衡（保守：无无人管理协程，阈值超长在同请求内归一）；②rank=NULL 锚先重平衡再排序；③范围外创建点 rank 留 NULL；④hypothesis 未引入（不在依赖中，属性测试用固定 seed random 替代，禁新增依赖）；⑤并发同空隙争抢由 (project_id, rank) 唯一约束显式 409（而非重算重试——重复 rank 比可见冲突更糟）。
- 范围外发现：无。
- 需要决策的问题：无。

## JR-W01 实施记录（2026-09-29）

- 提交：0aa741e「Task: JR-W01 / feat(workflow): read lifecycle through status categories and board columns」（24 文件 +1050/-30）。
- 状态分类：新模块 backend/app/work_items/categories.py——StatusCategory=Literal["todo","in_progress","done"]；STATUS_CATEGORIES 七状态全覆盖（needs_triage/needs_review/ready_for_planning→todo，in_progress/needs_validation→in_progress，done/closed→done）；status_category(status)（未知 raise ValueError「未知事项状态: {status}」）；statuses_in_category(category)->frozenset（@lru_cache 保证派生常量 identity 稳定）。needs_review 语义核对：种子工作流规则（workflows/router.py:47-49）显示它是开工前评审队列（needs_triage→needs_review→ready_for_planning），归 todo 类，与任务卡假设一致。
- 硬编码替换（12 处/10 文件，行为不变）：DONE_CLASS_STATUSES（status.py:35）改为 statuses_in_category("done") 派生（成员判断直接用 frozenset）；SQL IN 用 sorted(statuses_in_category(...))；metrics/team_health.py:34、throughput.py:43,59、lead_time.py:29,45、cycle_time.py:79,123,158、prediction.py:169、wip.py:72、insights/router.py:57,60（todo 列表用 statuses_in_category("todo")）、workspace/queries.py:135,143、dashboards/service.py:241、ai/schedule_drafts.py:88。dora.py:169 的 done/closed 是外部 tracker Issue 语义，不动；flow_stages.py 的 needs_review/ready_for_planning 是阶段语义，不动。
- 看板多状态列：KanbanColumn 加 statuses JSON nullable 列；app/lean_kanban/service.py 新 column_status_keys(col)（statuses 列表否则回退 (status_key,)）、column_wip 改多状态统计、serialize_board_column 输出增加 statuses；DEFAULT_COLUMNS 改为覆盖全部 7 状态的默认看板（待处理 [needs_triage,needs_review,ready_for_planning] / 进行中 [in_progress] wip5 / 待验证 [needs_validation] wip3 / 完成 [closed,done] is_done_column）；新 ensure_default_board(db, project_id)（幂等：已有看板返回 None）；create_project 创建后自动生成默认看板。
- 迁移 20260928_0013（down_revision=20260928_0012）：kanban_columns 加 statuses JSON；存量无看板项目回填默认看板（裸 SQL，project_id 绑定须 uuid.UUID(str(x)).hex 兼容 SQLite CHAR(32) hex 格式）；downgrade 仅 drop statuses 列，回填看板保留——自主决策（回填数据不是列的衍生，删除会丢用户配置）。
- transitions 端点：新模块 app/work_items/transitions.py——allowed_transitions(db, user, work_item) 返回 sorted 目标列表 {to_status, to_category, source: "default"|"workflow_rule"}；固定表 ALLOWED_TRANSITIONS[current] 恒可达（source=default），活跃规则目标经角色过滤（role=get_project_role；allowed_roles∈{None,"",role,"any"}，与 ensure_workflow_transition 一致）后加入（source=workflow_rule）；scope 语义与写路径一致：project 规则 AND (team 匹配 OR team IS NULL)，team 规则只作用 team_id 匹配的事项且对同一 to_status 覆盖 project 规则。端点 GET /work-items/{work_item_id}/transitions（WorkItemTransitionsResponse{work_item_id,current_status,current_category,transitions}，经 get_visible_work_item 可见性检查）。
- 测试：tests/test_status_category.py 14 用例（分类全覆盖/成员/未知 raise/派生 identity；transitions 固定表、终态空、member 规则 owner 不可见、通配 None/any、team 优先与隔离、inactive 忽略、HTTP 200/404）；tests/test_board_config.py 4 用例（项目创建自动生成默认看板且 4 列覆盖 7 状态各恰一次、多状态列 WIP 统计+序列化、ensure_default_board 幂等、迁移回填+downgrade round-trip）。
- 门禁：BE 全量 2903 passed/110 skipped；pyright app scripts 0 errors；ruff passed；迁移链 upgrade head + check 干净（含 0013）；generate:api-types 已更新（WorkItemTransitionsResponse 等）。
- 文档：CONTEXT.md 加 Status Category（状态分类）与 Board（看板）术语；api-reference.md 加 GET /work-items/{work_item_id}/transitions 行。
- 教训：①异步 session 中 expire 后的 identity-map 实例访问属性会触发同步 refresh → MissingGreenlet；重新加载已存在实例须 select + execution_options(populate_existing=True)（selectin relationship 才会装填），且外键值须在 expire 前捕获；②expire_all() 是同步方法不能 await；③新 flush 对象的 relationship 惰性加载在异步上下文非法，先 expire 再 populate_existing 查询；④默认看板「进行中」列不能直接用 statuses_in_category("in_progress")（含 needs_validation 会与待验证列重复覆盖，7 状态总和变 8）。
- 自主决策：①回填的默认看板在 downgrade 时保留；②transitions 的规则角色过滤是端点侧新语义（写路径 ensure_configured_status_transition 不检查 role_required，见范围外发现），端点按"当前用户可达"定义过滤；③team 规则可见性镜像写路径 scope（team_id 匹配才可见）。
- 范围外发现：ensure_configured_status_transition（app/work_items/service.py:81）按 (from,to) 精确匹配规则但不检查 role_required——工作流规则配置的角色约束在事项状态写路径不生效（workflows/core 的 ensure_workflow_transition 有检查）；未改动，避免改变现有行为（任务卡要求"不改变现有行为"）。
- 需要决策的问题：写路径是否应强制 role_required（行为变更），留验收人决策。

## JR-M08 实施记录（需求域并入事项，三提交制）

- **提交1 94c0960**（结构+数据迁移）：LegacyIdMap 模型；WorkItem 加 requirement_kind/business_value/value_outcome/value_metric/stakeholder 五列；迁移 20260928_0014 逐行把 requirements 迁为 requirement-kind WorkItem 并写 legacy_id_map、回填 test_cases/test_case_drafts/sprint_items.work_item_id。
- **提交2 b08a41a**（消费方切换）：resolve_requirement_work_item_id 统一解析（WorkItem 直配 → legacy_id_map）；requirements router 与 MCP 需求工具降级 410/迁移提示 stub；analytics/traceability/value_maps/search/testing/comments 全部改查 requirement-kind WorkItem；顺带修 ai_sdlc apply_sdlc_plan 漏传 parent_id 与 adopt 回执双记 created_wi_ids/created_req_ids 两个产品缺陷。
- **提交3 e6c7fa4**（模型删除+接口下线+前端）：迁移 20260928_0015 断言全映射后删 issues FK、三表 requirement_id 与 requirements 表（SQLite batch 坑：drop_column 前先 drop 关联索引；unnamed FK 用 naming_convention 定位删除）；删 Requirement 模型及全部关联；issues.requirement_id 留列去 FK（JR-M05 转 relates_to）；前端 Requirements 页跳转 /work-items，TestCases/Dashboard/ProjectDetail 改 workItemsApi + requirement_kind 客户端过滤（服务端过滤待 JR-U05 RQL）；client.ts 删 requirementsApi；api types 再生成；顺带修 0013 迁移 PG 兼容（randomblob→Python id、裸 SQL uuid 按方言、布尔字面量参数绑定）。
- 实际改法详见 design/M08-requirement-merge.md（计划目录内）。
- 门禁：BE 全量 2902 passed/110 skipped；PG 套件 103 passed；SQLite+PG 空库迁移链 upgrade→check→downgrade→upgrade 干净；FE vitest 154 passed + eslint + tsc + build；grep 证明 backend/app（迁移脚本除外）无 Requirement 模型引用。
- 教训：①跑 alembic 必须显式 RDTOOLS_DATABASE__URL（曾误指向 dev 库，第一条 DDL 即失败无副作用）；②PG drop_all 会因 metadata 外残留表失败，测试库重建用 DROP SCHEMA public CASCADE（asyncpg 需两条语句分开、AUTOCOMMIT）；③SQLite batch drop_column 需先删表上索引；④unnamed FK（SQLite）只能 batch naming_convention 定位删除。
- 自主决策：410 而非 404（HTTP 语义+客户端可感知）；U05 前需求过滤客户端做；0013 PG 兼容修复纳入本任务提交。
- tasks.json：JR-M08 → ready_for_acceptance，commit_shas=[94c0960, b08a41a, e6c7fa4]。

## JR-M05 实施记录（Issue 数据并入 WorkItem）

- 提交 37bc97a：work_items 新增 severity/environment/reproduction_steps 三列；迁移 20260928_0016 逐行把 issues 复制为 work_items（类型映射 epic/story/task/bug、incident→bug+自动 incident 标签、improvement→change；状态映射 open/triaged→needs_triage/ready_for_planning、in_review→needs_validation、resolved→done+resolution=done、reopened→needs_triage），写 legacy_id_map(entity_type='issue')，重跑幂等；issue_key → work_item_key_aliases（by-key 仍可解析，迁移测试用真实 resolve_work_item_key 异步验证）；labels 逗号串解析为项目级 labels+关联；related_work_item_id 与 requirement_id（经 legacy map）→ relates_to；release_id → release_items；sprint_id → sprint_items（bug/incident→item_type bug，状态映射 resolved/closed→done）；test_case_id 回链 test_cases.work_item_id；ai_triage → 系统评论（author=reporter，标注「迁移自原 AI 分诊」）。number 沿 projects.next_work_item_number 分配、rank 尾插 increment。issues 表保留（JR-M06 退役 API 面）。downgrade 按 legacy map 反向清理全部卫星行并 drop 三列。
- 映射文档：docs/plans/2026-09-28-jira-replacement/design/M05-issue-mapping.md（与迁移代码逐项一致）。
- 方言教训：裸 sa.text() 参数绕过 GUID TypeDecorator，PG 原生 uuid 拒绝无连字符 hex——_new_id(bind) 按方言生成（同 0013 修复）。
- 门禁：BE 全量 2903 passed/110 skipped；pyright 0 errors；ruff clean；MIG scratch 空库 upgrade→check→downgrade 0016→upgrade→check 干净；PG 套件 103 passed。
- 范围外发现：tests/test_redis_notify.py::test_subscriber_falls_back_to_database_after_redis_disconnect 在全量套件负载下偶发失败（共享 db_session 被 stream 轮询任务与测试主体并发使用，0.01s/0.03s 时序余量 → "This session is provisioning a new connection; concurrent operations are not permitted"；单测稳定通过，复跑全量已绿）。属测试自身竞态，修复超出本任务卡范围，仅记录。
- tasks.json：JR-M05 → ready_for_acceptance，commit_shas=[37bc97a]。

## JR-M06 实施记录（Issue 表删除与 API 退役）

- 提交 1a9468f（53 文件 +1377/-2356）："refactor(issues): read defects from work items and retire issues API"。
- 回滚备份（任务卡要求，删除表的迁移不可逆）：实施前备份 backend/rdtools.db → backend/rdtools.db.bak-pre-m06-2026-09-29（未提交）。
- 迁移 20260928_0017_issue_table_drop：upgrade 前置守卫（LEFT JOIN legacy_id_map 统计未映射 issues 行，>0 抛 RuntimeError 拒绝执行）→ work_items 加 source_key(String(255)，唯一约束 uq_work_items_source_key) 并经 legacy map 从 issues 回填 → DROP issues。downgrade：drop source_key + 约束，重建空 issues 壳表（数据留在 work_items，无法忠实还原为 issue）；重建 DDL 中 related_work_item_id 的 FK 必须显式命名 name="fk_issues_related_work_item_id_work_items"（20260928_0007 downgrade 按名 batch drop，SQLite 反射依赖精确名称——首版未命名导致 downgrade 链 ValueError: No such constraint）。
- 消费方切换（缺陷 = WorkItem.type=="bug"）：metrics/dora（incident 并入 bug 注释说明）、metrics/quality_trends（_DEFECT_FILTER="bug"）、defect_analysis（_OPEN_STATUSES 四态，resolved→done；get_distribution 漏改的 bug.assignee_id→bug.owner_id 由测试暴露修复）、pm_assessment（open_bugs 计数补 type 过滤）、core/entity_scope（"issue" 走 legacy_id_map 解析）、traceability（缺陷经 WorkItemLink relates_to 关联）、search（type=bug，entity_type 输出 "work_item"，仍接受 "issue" 参数）、ci_integration + delivery/verification（CI 失败单 = type=bug + source_key="ci:{intent}:…" 查重）、analytics（by_type 形状保留 {"bug": n}）、automations（legacy issue 规则经 _LEGACY_ISSUE_STATUS_MAP 状态映射 + legacy_id_map id 解析走受治理 change_work_item_status；create_issue 动作改建 type=bug WorkItem + key alias）、core/base_crud docstring、models/__init__ 删 Issue 导出。
- API 退役：app/issues/{service,schemas}.py 与 app/models/issue.py 删除；app/issues/router.py 重写为 7 端点 410 stub（include_in_schema=False，{"code":"issues_retired","message":…}，历史 issue_key 指引 work-items by-key）。MCP issues 工具同样退役 stub；comments/reports MCP 工具改查 WorkItem。
- 前端：/issues 路由 <Navigate to="/work-items?type=bug" replace />；WorkItems.tsx 首载 ?type= 初始化类型筛选（白名单校验）。
- 测试：新 tests/test_issue_consumers_parity.py（对照基线 1eca95a legacy Issue 查询语义，钉 DORA CFR/MTTR、质量趋势密度/逃逸、缺陷分析分布）与 tests/test_issue_table_drop_migration.py（0016→0017 往返，含未映射拒绝守卫、source_key 回填、空壳重建、再 upgrade）；约 20 个测试文件按 bug WorkItem 语义重写；test_issue_service/test_issues_service_extra 随模块删除（git rm）；test_issues_api 重写为 410 矩阵 + openapi 不泄漏检查；test_crud_api 的 issue CRUD 改退役断言。
- 门禁：BE 全量 2895 passed/7 skipped；PG 套件 103 passed（需先手工清理 rdtools_test 库残留的旧 issues 表——conftest 的 Base.metadata.drop_all 不删 metadata 外遗留表，issues_test_case_id_fkey 阻塞 drop test_cases；DROP TABLE issues CASCADE 后全绿）；pyright app/scripts/evals 0 errors；ruff clean；空库 alembic upgrade head + check 干净；FE vitest 156 passed、eslint/tsc/build 通过；generate:api-types 更新（-479 行，/issues 路径出表）。
- grep 证明：backend/app、mcp_server 无 `from app.models.issue` / IssueResponse 引用（迁移脚本除外）；docs/api-reference.md 与 architecture.md 本就无 issues 段落，CONTEXT.md 术语表已列 Issue 为避免用词——DOC 门禁无需改文档。
- 教训：①SQLite 迁移重建表时，后续按名 drop 的约束必须显式命名（0007 依赖）；②PG 测试库（persistent rdtools_test）升级后残留 legacy 表会让 conftest drop_all 报 DependentObjectsStillExistError，重置测试库即可；③改表迁移的 downgrade 重建 DDL 要与历史 batch 约束名逐一对账。
- 自主决策：①保留 PermissionResource 枚举的 "issues" 成员（存量权限行兼容，无端点再服务该资源）；②workflow 种子文本「失败项已建 Issue」保留（种子数据非消费方）；③frontend issuesApi 定义保留（仅类型面，无调用方）；④410 错误体升级为 {"code","message"} 稳定结构（M08 requirements 先例是纯字符串 detail，见 b 记录）。
- tasks.json：JR-M06 → ready_for_acceptance，commit_shas=[1a9468f]。

## JR-M09 实施记录（SprintItem 收窄为迭代成员关系）

- 提交 bd2829e（39 文件 +1387/-439）："refactor(sprints): make sprint items pure membership of work items"。
- 状态映射（以代码实际枚举为准，写入执行记录）：SprintItemStatus 实际枚举 = todo/in_progress/in_review/done → 迁移映射 todo→ready_for_planning、in_progress→in_progress、in_review→needs_validation、done→done；downgrade 反向 done/closed→done、in_progress→in_progress、needs_validation→in_review、else→todo。
- 模型：SprintItem 删 title/description/status/story_points/item_type 五列与 SprintItemType/SprintItemStatus 枚举；work_item_id NOT NULL + uq_sprint_item_sprint_work_item(sprint_id, work_item_id)；新增 SPRINT_BOARD_BUCKETS（needs_triage/needs_review/ready_for_planning→todo、in_progress→in_progress、needs_validation→in_review、done/closed→done）；work_item relationship lazy=selectin。教训：编辑时误删 import uuid 致 Mapped[uuid.UUID] 注解解析失败。
- 迁移 20260928_0018（down_revision=20260928_0017）：_convert_orphans（未关联条目建 type=task WorkItem，title/description/story_points/assignee 保留，reporter=assignee 或 project owner，number 走 projects.next_work_item_number、rank 尾插 increment(MAX)、key alias f"{project.key}-{number}"、source_summary='sprint_item_migration'、保留原 created_at/updated_at）→ _dedupe_memberships（ROW_NUMBER 两遍：同迭代重复保留最新 created_at DESC,id DESC；跨 planning/active 迭代保留最新 sprint，s.created_at/s.id/wi.created_at/wi.id DESC）→ 单次 batch_alter_table（work_item_id NOT NULL + drop 5 列 + unique constraint）。首版漏 priority NOT NULL（work_items.priority 无默认）导致 INSERT 失败，补 'medium'。downgrade：drop unique → 加列（item_type/title/status server_default）→ 从 work item 回填 → 清 server_default；转换的 WorkItem 保留。
- API：SprintItemCreate{work_item_id 必填, assignee_id, reviewer_id}；SprintItemUpdate{assignee_id, reviewer_id}（work_item 关联不可变）；SprintItemResponse 投影 title/type/status/story_points/number/key/work_item_status/work_item_owner_id/work_item_revision。add_sprint_item 校验顺序：404 未知事项 → 422 跨项目 → 422「该事项已在迭代中」（同迭代）→ 409「该事项已在进行中的迭代中」（第二个 planning/active 迭代，completed/cancelled 不受限）。board 改 4 桶（todo/in_progress/in_review/done）。WorkItemResponse.sprint（WorkItemSprintBrief{id,name,status}）经 attach_sprint_info 批式附加（仅 planning/active），接入 12 个 work-items 端点。
- 消费方切换（done 桶 = WorkItem.status ∈ done/closed）：sprint_reports/service（velocity join WorkItem sum story_points；cumulative flow 按 SPRINT_BOARD_BUCKETS 分桶）、metrics/sprint_velocity（点数/剩余/完成全走 wi）、metrics/prediction、pm_assessment、projects 统计、scheduler/snapshot（int() 取整）、ai/context 与 ai/schedule_drafts 投影（勘察遗漏，测试暴露 AttributeError 后补）。
- 前端 Sprints.tsx：WORK_ITEM_BUCKETS 状态映射（兼容中文旧值）、boardColumns 改英文桶 key、itemTypeColors 扩英文 type、computeProgress 按 bucket==='done'；api types 再生成（+41/-34）。
- 测试：新 tests/test_sprint_membership.py（409 第二进行中迭代/completed 迭代可加 + velocity 固定数据集 done5+closed3=8 口径钉死）与 tests/test_sprint_item_membership_migration.py（真实 alembic 链往返：已关联保留/未关联转换断言 title/status=needs_validation/story_points=3.0/source_summary/重复与冲突 keep-latest/唯一约束 IntegrityError/downgrade 回填再 upgrade）；适配 15+ 既有测试文件（SprintItem 构造全部改 membership 形态，title 断言改 work_item.title）。教训：①迁移测试种子必须与 counter 一致（next_work_item_number 要大于已手工种下的 number，否则 UNIQUE(project_id,number)）；②sprint 创建端点忽略传入 status（恒 planning），测试需 PUT 显式改状态；③bash 每次调用 cwd 重置，跨调用需显式 cd；④VelocityData 字段名是 sprints 不是 points。
- 门禁：BE 全量 2902 passed/110 skipped；PG 套件 103 passed；pyright app scripts 0 errors；ruff clean；空库 SQLite upgrade head→check→downgrade 0017→upgrade 干净（converted=0）；FE vitest 156 passed、eslint/tsc/build 通过；generate:api-types 更新。
- 自主决策：①membership 的 work_item 关联不可变（Update 仅 assignee/reviewer，任务卡未要求改绑）；②409 仅约束 planning/active 目标迭代（completed 历史迭代可加入）；③报表口径变化：velocity/cumulative flow 的 done 桶由 SprintItem.status 改为 WorkItem.status∈{done,closed}，点数由 SprintItem.story_points 改为 WorkItem.story_points（任务卡「口径变化逐项说明」）；④同迭代重复 422 优先于跨迭代 409（具体原因优先于一般规则）。
- tasks.json：JR-M09 → ready_for_acceptance，commit_shas=[bd2829e]。

## JR-M09 实施记录（补充：E2E 修复提交 ee02b40）

### 背景
M1 里程碑末 verify-all.sh 12/13 PASS，E2E 3 个失败。诊断与修复如下（均为 Task: JR-M09 追加提交 ee02b40）。

### ① Intake 面板竞态（frontend/src/pages/WorkItems.tsx）
- 现象：e2e/main-delivery-chain.spec.ts:46 `getByPlaceholder(/粘贴需求/).fill()` 60s 超时，截图显示 toggle 按钮已点击但 textarea 不在 DOM。
- 根因（产品级 UI 竞态，非 JR-M09 前端改动引入）：intakeOpen 初始 true；auto-collapse effect 在 items 加载且有数据时收起一次。测试在 items 返回前点击 toggle（把 true 翻成 false 关闭面板），items 随后返回（JR-M09 attach_sprint_info 增加额外查询使 list 端点变慢，竞态变确定性），effect 首次触发再次 setIntakeOpen(false) → 面板永久关闭。git diff 1eca95a..HEAD 证明 intake 相关前端代码与基线逐行一致（JR-P00 时 items 请求先于 click 完成）。
- 修复（产品侧，不改 e2e spec）：首次 items fetch settle 后才渲染 IntakeForm（initialLoadSettled state），并在 load() 内与加载同步收起（不再依赖 effect 时序），消除 open→snap-shut 闪烁窗口。
- 适配：src/__tests__/pages/WorkItemBrief.test.jsx 3 处 getByRole(展开或收起多入口粘贴整理) 改 findByRole（面板现在挂载于数据 settle 后）。vitest 156 passed。

### ② E2E spec 仍调已 410 的 /requirements 端点（JR-M08 遗留被 ① 掩盖）
- 现象：修复 ① 后测试推进，暴露 `POST /api/v1/requirements/ -> 410`（app/requirements/router.py 自 JR-M08 起为稳定 410 stub）。
- 修复（spec 适配，证据=410 stub 文案明确指引改用 work-items）：main-delivery-chain 与 ai-drafts spec 改为 POST /api/v1/work-items/（type=requirement、requirement_kind=functional；TestCases 页「选择需求」下拉按 requirement_kind 非空过滤），drafts/generate 传 work_item_id；ai-drafts 断言 entry.work_item_id。
- 结果：E2E 6/6 passed；verify-all.sh 13/13 PASS（BE、BE-COV、COMPILE、TYPE、LINT、MIG、PG、API、FE-LINT、FE-TEST、FE-TYPE、FE-BUILD、E2E）。

### 提交
- ee02b40（4 文件 +26/-15）：WorkItems.tsx、WorkItemBrief.test.jsx、两个 e2e spec。

## JR-U01 实施记录

### 提交
- 提交 2a6675a（13 文件 +1345/-6）："feat(ui): add work item detail page with permalinks"。

### 后端
- 工作事项关联 API：GET /work-items/{id}/links（双向列出，direction=outgoing/incoming，端点 brief 含 id/key/title/status/type）；POST（self-link→422「事项不能与自身建立关联」、target 不存在→404、重复同向关联→409「该关联已存在」、AuditService 记 work_item.link_add/link_remove）；DELETE /{id}/links/{link_id}（不涉及该事项→404）。
- activity GET /activities 新增可选 entity_type/entity_id 过滤（事项详情页历史用）。
- schemas 新增 WorkItemLinkCreate/WorkItemLinkItemBrief/WorkItemLinkResponse。

### 前端
- 新路由 /browse/:key（App.jsx lazy），新 src/features/work-item-detail/WorkItemDetailPage.tsx：头部（类型/key/复制链接/标题就地编辑失焦保存）；字段栏（状态下拉仅列 transitions 目标、负责人（teamsApi.listMembers）、报告人、优先级、故事点、标签、迭代（只读）、开始/截止日期、解决结果）；描述、子任务就地新建（type=subtask, parent_id）、关联增删（目标 key 输入→getByKey 解析→创建）、附件列表、评论、历史、开发/AI 占位面板。
- 别名 key：响应 canonical_key ≠ 请求 key 时 navigate(/browse/canonical_key, {replace:true})（ref 守卫一次）；403→🔒页、404→🔍页（testid detail-forbidden/detail-not-found）。
- CAS：每次保存带 expected_revision；409→冲突横幅（testid conflict-banner）+「刷新（保留输入）」按钮（get 重读 revision，title/description/labels 草稿不重置）；其余字段编辑即保存（onBlur/onSelect）。
- WorkItems.tsx：selectItem 包装器把选中事项同步进 URL ?selected=KEY（onClose 删参数，replace 导航）；load() 按该参数定位初始选中；BoardView/ListView/DetailPanel 全部改走 selectItem。教训：BoardView/ListView 的 setSelected prop 类型是 Dispatch<SetStateAction>，selectItem 需兼容 updater 函数形态（函数形态不写 URL）。
- client.ts：workItemsApi 补 getByKey/transitions/children/links{list,create,remove}/rank；activitiesApi.listEntity。（attachmentsApi/componentsApi 已存在，无需新增。）

### 测试与门禁
- 新 backend/tests/test_work_item_links_api.py（CRUD/双向/self-422/重复409/未知target404/未知事项404）；test_activity_api.py 增 entity 过滤用例（同毫秒条目顺序不定，断言用 sorted——教训）。
- 新 frontend/src/__tests__/features/work-item-detail/WorkItemDetailPage.test.tsx（7 用例：加载/别名跳转/403与404/CAS 状态保存/409 保留输入并刷新/子任务+关联/评论）。
- 新 frontend/e2e/work-item-detail.spec.ts（永久链接打开、改状态、改负责人、内联子任务、按 key 加关联、刷新保持、未知 key 404 页）。
- 门禁：BE 全量 2905 passed/110 skipped；PG 103 passed；pyright app scripts 0 errors；ruff clean；MIG 空库 upgrade head→check 干净；FE vitest 163 passed、tsc/eslint/build 通过；generate:api-types 更新；E2E 8/8 passed（含新 spec 2 条）。

### UX 操作路径清单
1. 列表/看板点击事项 → 侧栏打开，URL 带 ?selected=KEY（可分享）；关闭侧栏参数移除。
2. 分享/书签 /browse/PROJ-7 → 全页详情；旧别名（key 变更后）自动跳转规范 key。
3. 状态：详情页状态栏下拉仅列当前用户可达目标（transitions 接口）；选择即保存。
4. 并发冲突：他人先改 → 本端保存得 409 → 顶部横幅提示，输入不丢，点「刷新（保留输入）」合并后重试。
5. 子任务：详情页子任务区输入标题回车/点创建 → 立即出现在列表。
6. 关联：选类型（关联/阻塞/重复）+ 目标 key → 添加；列表可移除。
7. 评论/历史：底部评论框回车发送；历史区展示该事项 activity。
8. 无权限/不存在：分别显示 403、404 页面，可返回事项列表。

### 自主决策
- 侧栏不含「组件」「父级」「修复版本」可编辑控件：WorkItem 无 fix_version 字段（任务卡列了修复版本）；组件/父级编辑留待后续（父级只读展示，组件经既有 components 端点可管理）——保守方案，记此备考。
- 关联去重仅按 (source, target, link_type) 精确判重，不判反向重复（blocked_by 语义由方向字段表达）。
- 冲突刷新仅重读 revision 与服务端字段，保留 title/description/labels 草稿；其余字段以服务端为准。
- 新事项创建后 WorkItems.tsx selectItem 同步 URL（adopt 流程 setSelected 未改，避免扩散改动）。

### tasks.json
- JR-U01 → ready_for_acceptance，commit_shas=[2a6675a]。

## JR-U02 实施记录

### 提交
- 提交 98bfbc7（14 文件 +888/-21）："feat(ui): markdown editing with mentions and pasted images"。

### 后端
- 新 app/mentions/service.py：MENTION_PATTERN = `@\[([^\]\n]+)\]\(user:([0-9a-fA-F]{32}|[0-9a-fA-F-]{36})\)`；extract_mention_ids（有序去重、坏 uuid 忽略）；resolve_project_mention_ids（ProjectMember + project.owner_id 视为成员；非成员提及静默忽略不阻断保存）；notify_new_mentions（old→new 差集通知，actor 不自通知，返回条数；标题「{actor} 提及了你」）。
- 评论：新 PATCH /comments/{id}（仅作者可编辑，403「只能编辑自己的评论」；CommentUpdate{content}）；create/edit 后 notify_new_mentions（project_id 经 resolve_entity_project_id，entity_type="work_item" 直接命中 _DIRECT_PROJECT_MODELS）。
- 工作事项：update_work_item 开头捕获 previous_description；labels 写入后若 description ∈ field_changes 则 notify_new_mentions（entity_label=f"事项 {key or id}"）。注意 early-return 路径（无变更）天然不发。

### 前端
- 依赖：新增 marked ^18.0.14（任务卡明确要求轻量 Markdown 库；dompurify 已有）。
- MarkdownView：renderMarkdown = preprocess（mention→`<span class="mention" data-user-id>`、`![alt](attachment:id)`→`<img data-attachment-id>`）→ marked.parse（gfm+breaks, async:false）→ DOMPurify.sanitize（ALLOWED_URI_REGEXP 放行 attachment:）；useEffect 把 data-attachment-id 图片经 attachmentsApi.download 转 objectURL（卸载 revoke）。
- MarkdownEditor：工具栏（标题/加粗/斜体/列表/任务列表/代码块/链接/表格，block 型插行首，wrap 型包裹选区）、预览切换（编辑/预览）、粘贴/拖入图片→attachmentsApi.upload(FormData: file/entity_type/entity_id)→插入 `![filename](attachment:id)`、@ 提及自动补全（光标前 /@([^\s@]*)$/ 匹配 members，插入稳定 token `@[显示名](user:uuid) `）。
- 详情页接入：描述区 MarkdownEditor（含保存描述按钮，变更时显示）+ 评论列表 MarkdownView + 评论输入 MarkdownEditor（均传 members/entityType=work_item/entityId）。教训：WorkItemDetailPage 旧 vitest 用 comment-input testid，改 detail-comment-textarea。

### 测试与门禁
- 新 backend/tests/test_mentions.py 6 用例：解析（去重/坏uuid/None）、评论提及成员通知+actor 不自通知、非成员提及 0 通知、编辑只对新提及通知（保留旧提及不重复、移除提及不通知）、描述更新提及只通知一次（同内容重存不重复、改其他字段不通知）、notify_new_mentions 返回计数。
- 新 frontend/src/__tests__/components/Markdown.test.tsx 9 用例：XSS 净化（script/onerror/javascript: 链接）×2、GFM 基础渲染（标题/任务列表 checkbox/代码/表格/链接）、mention chip 无 user: href、附件图 objectURL 解析、工具栏插入、预览净化、@ 自动补全插入 token、粘贴图片上传。
- 教训：marked 的 GFM 任务列表渲染 `<input disabled="">` 无 type 属性（断言用 `<input` + `checked=""`）；同一行内 raw HTML 后的 markdown 不再解析（XSS 用例要分行）；jsdom 点击不改 caret（setSelectionRange 手动定位）；控制组件 props 不变时 userEvent.type 不可靠。
- 门禁：BE 全量 2911 passed/110 skipped；ruff clean；pyright app scripts 0 errors；FE vitest 172 passed、tsc 0 errors、eslint 0 errors、build 通过；generate:api-types 更新（comment PATCH）；E2E 8/8 passed。

### 自主决策
- 非成员提及采用「静默忽略」（验收允许「拒绝或忽略」——忽略不阻断保存更保守）。
- 通知载体复用 create_notification（in_app 通道，无 NotificationType 枚举——模型本无该枚举），标题「{actor} 提及了你」。
- 图片以 `![alt](attachment:id)` 存储、渲染时经鉴权接口换 objectURL（img src 直接指向 API 会 401，token 无法进 img 请求头）。
- 新依赖仅 marked 一个（任务卡明示）；编辑器为自研轻组件（未引入重型编辑器框架）。

### tasks.json
- JR-U02 → ready_for_acceptance，commit_shas=[98bfbc7]。

## JR-U05 查询语言 RQL：解析、编译与权限（实施）

- 状态：ready_for_acceptance
- 提交：4c6e8a5（Task: JR-U05 / feat(search): add RQL query language with enforced visibility，13 文件 +2212/-2）
- 实现：backend/app/search/rql/ 六文件（errors/lexer/parser/fields/compiler/__init__），手写递归下降解析器，无新依赖。20 字段（fixVersion 无模型列，按未知字段拒绝——自主决策）；运算符 = != ~ !~ > >= < <= IN NOT IN IS [NOT] EMPTY；AND/OR/NOT 括号，多级同级平铺；多字段 ORDER BY（RQL_SORTABLE_FIELDS 无 key/title——组合串/非列）；函数 currentUser()/openSprints()/closedSprints()（=completed+cancelled，SprintStatus 无 closed 枚举成员，pyright 抓出原实现会 AttributeError）/now()/startOfDay(±Nd)/startOfWeek()。编译为 SQLAlchemy 表达式，visibility_condition（admin None；否则 reporter∈me ∪ ProjectMember ∪ owned projects）强制附加在用户表达式之后，OR/NOT 不可逃逸。
- 端点：POST /api/v1/search/work-items（分页，错误 400 detail={"message","position"}，0 起始偏移）；GET /api/v1/search/rql/suggest?q=&field=。docs/rql.md 完整语法/示例/错误格式/权限语义。
- 门禁：BE 全量 3048 passed/111 skipped；PG 全量 104 passed（tests/postgres 全部）；pyright app 0 errors；ruff clean；generate:api-types 已更新。
- 测试：tests/search/test_rql_parser.py 114 条（表驱动 OK/ORDER/ERROR 含精确 position）；tests/search/test_rql_compiler.py 23 条（注入载荷前后计数不变、权限泄漏 9 查询形状含 OR/NOT/间接 key/parent/epic、API 可见性+400 结构+suggest、12 个不支持组合带 position）；tests/postgres/test_rql_parity.py（同数据集 SQLite vs PostgreSQL 30 条查询结果一致，PG 引擎 drop/create schema + 本地 :memory: SQLite create_all）。
- 教训：①parse 报错时 run_query 会抛 RqlError——注入测试须捕获视为拒绝；②PG 测试包跳过开关环境变量是 RDTOOLS_TEST_POSTGRES_URL（写 RDTOOLS_DATABASE__URL 会静默 skip）；③PG 侧 dataset 的"其他用户"必须加 ProjectMember，否则可见性条件过滤为空（测试自身 bug 非 product bug）；④SQLite/PG 对 NULL 排序位置不同（PG DESC NULLS FIRST），parity 测试不能比对带 NULL 排序键的 ORDER BY 顺序，RQL 字段集也无唯一非空排序键→全部用集合比较；⑤pyright 严格模式抓出 SprintStatus.closed 不存在（真 bug）。
- 编译器修复的真缺陷：parent/epic key 子查询误用本行 id 匹配（parent = "X-1" 返回 X-1 自身而非其子项）；description NULL 使 text !~ 全表为空（func.coalesce）；_user_id_subquery 裸 Select 进 IN 列表报 ArgumentError（scalar_subquery）。
- 自主决策：closedSprints() 含 completed+cancelled；startOfDay 参数为 Function 时显式报错；RqlSearchResponse.items 类型 list[WorkItemResponse]；无 hypothesis 依赖（parser 用表驱动非属性测试，任务卡要求"表驱动语法测试 ≥80 条"）。

### tasks.json
- JR-U05 → ready_for_acceptance，commit_shas=[4c6e8a5]。

## JR-U03 看板拖拽流转、排序、泳道与快速过滤（实施）

- 状态：ready_for_acceptance
- 提交：7f0598b（Task: JR-U03 / feat(ui): drag-and-drop board with ranking and swimlanes，12 文件 +1517/-5）
- 后端：GET /api/v1/work-items/board?project={key}（app/work_items/router.py，置于 GET /{work_item_id} 之前——否则 "board" 被 uuid 解析 422）。schemas 新增 BoardColumn{key,label,statuses,wip_limit}、ProjectBoardSprint、ProjectBoardResponse{mode: sprint|backlog, columns, items, epic_titles, users}。mode=sprint：取项目唯一 active Sprint（created_at desc）的成员事项；mode=backlog：项目内未完成事项（notin_ done/closed）；均按 rank nulls_last, created_at 排序。列由 SPRINT_BOARD_BUCKETS 反转分组，wip_limit 取列内状态 DEFAULT_WIP_LIMITS 最大值（done 列 None）。epic_titles=parent 中 type=epic 的 {id:title}；users={owner_id:username}（User 无 display_name）。
- 前端：/projects/:key/board → frontend/src/features/board/ProjectBoardPage.tsx（新，@dnd-kit/core+sortable+utilities，任务卡 scope 明示可加）。跨列拖拽=状态流转：dragStart 拉 transitions，不可达列拖动时禁用（opacity-40 pointer-events-none）；目标列 statuses ∩ 可达目标为空→toast 拒绝；多可达→status-choice 弹窗；成功后 best-effort rank 尾插+loadBoard+toast。失败→loadBoard 回弹+toast 显示后端 detail（axios interceptor 原样透传 error.response.data.detail）。列内拖拽=arrayMove 乐观重排→rank before_id/after_id，失败恢复+toast。泳道 无/负责人/史诗（resolveLane：users[owner_id] ?? '未分配'、epic_titles[parent_id] ?? '无史诗'）；快速过滤 只看我的/最近更新(7天)/标签；WIP 超限列头 board-wip-over-{key} 标红不阻止；PointerSensor(distance:4)+KeyboardSensor(sortableKeyboardCoordinates) 键盘拖拽；卡片点击跳 /browse/:key（复用 JR-U01 详情页——自主决策），拖后 250ms 内点击守卫；board-perf 徽章「首屏 Xms · 拖拽 Yms」记录性能数据。
- 测试：backend/tests/test_work_item_board_api.py 4 用例（backlog 列/标签/wip、sprint 模式激活、epic_titles/users 映射、404）；frontend/src/__tests__/features/board/ProjectBoardPage.test.tsx 10 用例；frontend/e2e/board.spec.ts 2 用例（跨列流转+拒绝回弹+列内排序+泳道+过滤；500 卡首屏<15s、拖拽<10s，数值写入 test annotations）。
- 门禁：BE 全量 3052 passed/111 skipped；PG 104 passed；pyright 0 errors（router sprint dict→ProjectBoardSprint 显式构造）；ruff clean（F841 修复）；FE vitest 182 passed；tsc/eslint/build 通过；generate:api-types 更新；E2E 10/10 passed。
- 教训：①dnd-kit arrayMove 语义=被拖卡插入目标槽位（拖第 2 张到第 1 槽→[b,a]）；②Playwright route.fulfill 无 data 选项，须 body: JSON.stringify(...)+contentType；③test.info().annotate 不存在，用 test.info().annotations.push({type,description})；④指针模拟拖到禁用列会落在最近可用 droppable 上——"不可放置"断言只能断言目标列未收到卡片，不能断言卡片原地不动；⑤流转腿需数据驱动：先 GET transitions 计算可达列再选拒绝腿目标列（bucketOfStatus 映射），避免依赖种子 workflow 的具体规则；⑥种子事项 owner_id 需显式设置（WorkItemCreate.owner_id 可空，e2e 负责人泳道才能显示用户名）；⑦e2e_bootstrap.py 直接 ORM 建 seed 事项（无 number/key），by-key 查不到——login-and-work-items 改为 project_id 过滤的 API 读取 + 事项池标题渲染断言；⑧旧 spec 断言「E2E 主链事项在列表首屏」被 500 卡数据淹没（/work-items 全局 limit=100 按最新排序）——这是测试过时的证据链。
- 自主决策：卡片点击跳详情页（任务卡未指定，复用 JR-U01 侧栏/详情更完整）；性能指标经 test.info().annotations 记录（board-perf 徽章同时实时展示）；500 卡数据测试后不清理（DB 每 e2e run 重建）；拒绝腿目标列数据驱动选择。
- tasks.json：JR-U03 → ready_for_acceptance，commit_shas=[7f0598b]。

## JR-U04 实施记录 — Backlog 与迭代规划（2026-09-29）

**状态**: ready_for_acceptance · **提交**: 7bbab27

### 实施
- 后端生命周期（backend/app/sprints/lifecycle.py 新增）：
  - `SprintLifecycleError(status_code, detail)`；`start_sprint(db, sprint)`：仅 planning 可开始（409「只有规划中的迭代可以开始」），同项目已有 active 迭代→409「该项目已有进行中的迭代」，成功置 active。
  - `complete_sprint(db, sprint, *, move_unfinished, next_sprint_id)`：仅 active 可完成（409）；next_sprint 校验（缺 id→422「请选择承接未完成事项的下一个迭代」；不存在/跨项目→422「下一个迭代必须属于同一项目」；非 planning/active→422「下一个迭代必须是规划中或进行中的迭代」；move_unfinished 非法→422）。done 语义=关联事项 status∈(done,closed)。backlog 模式删除未完成 membership（事项保留在项目）；next_sprint 模式 re-point membership（目标已有该事项 membership 则删除旧行防重复，计 moved）。`_upsert_snapshot`：同日已有 snapshot 先删后写（幂等），复用 `app.scheduler.snapshot._build_snapshot`。完成后 status=completed。
  - 端点 POST /sprints/{id}/start、POST /sprints/{id}/complete（SprintCompleteRequest{move_unfinished: Literal["backlog","next_sprint"], next_sprint_id}→SprintCompleteResponse{completed_items, unfinished_items, moved_items, snapshot_date}），均 ensure_project_permission(sprints/edit)；except SprintLifecycleError→HTTPException，**无 rollback**（验证先于变更；且测试 app_client 与 db_session 共享 session，rollback 会撤掉先前请求 flush 的数据）。
  - SprintItemResponse 增加 `work_item_rank`（project_sprint_item_response 投影 work_item.rank）。
- board 端点扩展（backend/app/work_items/router.py GET /work-items/board）：新增 `view` Query（auto|backlog，默认 auto）；view=backlog 强制 backlog 模式，且排除已加入本项目任一 planning/active 迭代的事项（子查询 SprintItem join Sprint）。auto 行为不变（JR-U03 兼容）。
- 前端 /projects/:key/backlog（frontend/src/features/backlog/BacklogPage.tsx 新增）：
  - 数据流：GET /work-items/board（auto，取 project_id/epic_titles）→ GET /sprints?project_id（filter planning/active，active 排前）→ 逐迭代 GET /sprints/{id}/items（按 work_item_rank 排序）+ GET listCapacities（容量徽标）→ GET /work-items/board?view=backlog。
  - 拖拽（@dnd-kit）：卡片 useDraggable + 卡片/分区 useDroppable（分区 id `sprint:{id}` / `backlog`）。列内重排=POST /work-items/{id}/rank（before_id/after_id，按悬停卡片几何中心判 before/after）；backlog→迭代=add membership；迭代→backlog=removeItem；迭代→迭代=先 removeItem 再 addItem（JR-M09 一事项仅属一个 planning/active 迭代）；多选（checkbox，shift 加选）整组移动。失败 load() 回弹 + toast 显示后端 detail。
  - 交互：就地新建迭代（create→toast「迭代已创建」）、就地新建事项（POST /work-items，JR-M04 尾插 rank）、开始迭代（409 toast 原文案）、完成迭代弹窗（choice backlog/next_sprint + 下一个迭代 select，确认后展示 完成/未完成/结转/快照日期）、左侧史诗面板（epic_titles + type=epic 事项）过滤全部分区。
  - sprintsApi 新增 listItems/start/complete/removeItem；workItemsApi.board 支持附加 query 参数。
- 测试：backend/tests/test_sprint_lifecycle.py 6 用例（第二个 active 409→完成后再开始成功、非 planning start 409、backlog 结转 membership 清理+快照计数、next_sprint 结转 moved 计数+去重（预置 membership 经 ORM 直插，因 API 409 拦截双迭代成员）、非法结转目标 422×4、非 active complete 409）；test_work_item_board_api.py 增 view=backlog 排除用例；vitest BacklogPage 9 用例；e2e backlog.spec.ts 1 用例全流程（新建迭代→拖入→开始→第二个 active 拒绝→完成结转→API 断言状态/清空/回池）。

### 教训
- backfill 事务性删除 membership 时已完成事项的 membership 保留（快照/历史语义），测试断言不能写 `items == []`。
- dnd-kit Droppable 的 id 带 `sprint:` 前缀时，业务 API 调用必须剥离前缀取裸 id（首版把 `sprint:{id}` 直接传给 addItem 导致 404「操作失败」toast）。
- Playwright `expect(...)` 无 toHaveTextContent（那是 vitest+jsdom 的），须用 toHaveText。
- e2e 中经 API 创建的数据需先 reload/等待前端 load 完成再操作 DOM；分区 testid 先渲染后填充数据，断言卡片前先 await 卡片可见。
- vitest 断言整段中文文本（`{n} 个事项 · {m} 故事点`）会被拆成多个 text node，用 getByTestId + toHaveTextContent。
- pyright 严格模式：SprintLifecycleError 的字面 dict 返回需显式构造响应模型。

### 自主决策
- 容量对比：ExecutorCapacity 是小时制（available_hours_per_day），与故事点不同量纲——迭代分区显示「点数合计 + 执行者数与总小时/天」徽标，不做点数↔小时换算（保守，避免伪造换算率）。
- 迭代分区排序复用 work_item.rank（迭代无独立排序键）；迭代内拖拽=改事项 rank（项目级 backlog 顺序随之变化），与任务卡「均按 rank 排序」一致。
- 409/422 错误文案由后端 detail 直出 toast（不前端硬编码），保证与验收「第二个拒绝并提示」一致。
- view=backlog 排除规则含 planning 迭代成员（不只是 active），避免同一事项同时出现在迭代分区与待办池。

### 门禁
- BE 全量 3059 passed / 111 skipped；pyright 0 errors；ruff clean；api-types 已再生成；
- FE vitest 191 passed（33 文件）；tsc/eslint/build 通过（eslint 仅 1 条 WorkItems.tsx 预存 warning）；
- E2E 11/11（新增 backlog.spec.ts）。

## JR-U06 — 事项导航器：RQL、保存过滤器与导出（实施）

**状态**: ready_for_acceptance ｜ **提交**: 16ff7a6 ｜ **建议提交信息**: feat(ui): issue navigator with RQL, saved filters and export

### 实施
- 后端：`app/filters/rql_convert.py`（新）— FilterCondition→RQL 纯转换（_FIELD_MAP title/description→text、owner_id→assignee、due_date→due 等；team_id/tags/completion_percentage 等无对应字段→报告不可迁移；text 仅 contains/not_contains→~/!~；_quote 值含单双引号→不可引用）；`collect_project_keys` async 解析 project UUID→key；`conditions_to_rql` 生成后 parse 校验失败→(None, report)。
- 模型：SavedFilter 加 `favorite`(bool) 与 `rql`(Text nullable)；conditions 列保留一版（rollback 窗口）。
- 迁移 20260928_0019：加列后遍历 saved_filters 转 RQL，失败行 rql NULL + warning「[filters-rql-migration] saved_filter %s (%s): rql 留空，未迁移条件 %s」，末尾 converted/skipped/total 汇总；downgrade drop 两列。
- API：filters save/update 接入 rql（显式 rql 优先 parse 校验 400 {message,position}；update 仅当 payload 含 rql/conditions 才处理，防 favorite 单独更新清空）；`POST /search/work-items/export`（RQL→compile 强制可见性→CSV 上限 10000 行）。
- 前端：`features/work-item-navigator/ItemNavigator.tsx`（新）— 基础模式条件行生成 RQL ⇄ 高级模式 RQL 文本框（suggest 补全 + 错误位置显示）互转不丢常用条件；结果表可配置列（localStorage）/列头排序（改写 ORDER BY）/分页/行点击开详情；?q= URL 分享；保存过滤器（私有/项目共享/收藏）；CSV 导出下载。
- WorkItems.tsx 重接：删 BoardView/ListView/typeFilter/priorityFilter；/issues 的 ?type=bug 转译为初始 RQL `type = 'bug'`（JR-M06 行为保留）。
- 测试：tests/test_filters_rql_migration.py（新，subprocess alembic；4 过滤器覆盖可迁移/项目/负责人/不可迁移+报告）；test_filters_extra.py +3；FE ItemNavigator.test.tsx 6 用例 + WorkItems.test.jsx 适配；e2e/search.spec.ts（构造查询/保存共享过滤器/重开/?q= 分享往返/收藏/导出 CSV 内容断言）。
- 文档：docs/api-reference.md 加 RQL Search 节（/search/work-items、/search/rql/suggest、/search/work-items/export，JR-U05 端点一并补录）+ filters 行注明 rql/favorite。

### 门禁
BE 3063 passed/111 skipped ｜ ruff clean ｜ pyright 0 errors ｜ MIG 空库 upgrade→downgrade→upgrade 干净 ｜ api-types 再生成（schema.d.ts +85） ｜ FE vitest 197 passed ｜ tsc/eslint/build 过（eslint 仅 WorkItems.tsx:176 预存 warning） ｜ E2E search.spec 1/1（全量 12 specs 待里程碑 verify-all）。

### 教训
- Playwright 无 toHaveTextContent，用 toHaveText。
- URL 断言用 `new URL(page.url()).searchParams.get('q')` 比对，不要手拼 encodeURIComponent（URLSearchParams 空格编码为 +，且 encodeURIComponent 不转义 '）。
- parseRqlToConditions 的括号拒绝需先剥除 `IN (...)` 列表括号，否则 IN 查询无法回退基础模式。
- .jsx 测试文件不能写 TS 类型注解（esbuild transform 报错）。
- vi.mock 整个 client 模块时必须补齐该页面用到的全部导出（searchApi/filtersApi），否则运行期 undefined。

### 自主决策
-JR-U05 的 /search 端点未录入 api-reference.md，本任务一并补录（RQL Search 节）。
- 保存过滤器允许无 project_id（全局私有）；项目共享需选中项目。
- 分享 URL 的跨用户权限隔离由后端 compile_rql 强制（JR-U05 测试覆盖 9 种查询形状），e2e 仅覆盖 URL 往返。
- fixVersion 无模型列，基础/高级模式均不提供（与 JR-U05 一致）。

## JR-U07 实施（批量编辑，提交 27c7f28）

**状态**: ready_for_acceptance | **提交**: 27c7f28 "Task: JR-U07 / feat(work-items): atomic bulk edit from search results"（11 文件 +995/-7）

### 实现要点
- 后端 `POST /work-items/bulk/edit`（backend/app/work_items/operations.py 新增 `bulk_edit_work_items` + `BulkEditRejected`；schemas.py 新增 `BulkEditRequest`；router.py 新端点）：单次上限 500，全部成功或全部不变。写前完整逐项预检（存在性/编辑权限 `ensure_work_item_access(edit)`/expected_revision/owner·component·sprint 引用完整性），任一失败抛 `BulkEditRejected(failures)`，router 映射 revision_conflict→409、其余→422，detail={"errors":[{id,code,reason}]}。
- status 字段复用 JR-W02 治理批量流转 `change_work_items_status`（自带权限+流转规则+CAS），其 `BatchStatusTransitionRejected` 映射为 `BulkEditRejected`；其余字段（owner_id/priority/labels_add/labels_remove/sprint_id/component_id）在预检通过后直接改写，变更项 revision+1，一次审计 `work_item.bulk_edit`（changed_fields 取并集，extra 含 item_ids/operations）。
- 迭代移动遵循 JR-M09 规则：目标 sprint 须同项目；事项已属另一 planning/active 迭代→整批 422「该事项已在进行中的迭代中」；已在目标迭代→幂等跳过。组件关联幂等（已关联跳过不加 revision）。labels 走 `apply_labels` replace-all（现值-移除+新增比对，集合相同则不动）；无项目事项跳过标签（apply_labels 对 project_id=None 静默跳过，我不加 revision）。
- 前端 ItemNavigator：行复选框+全选本页，选中后出现批量栏（状态下拉 7 态中文、负责人下拉=teamsApi.listMembers(projectId)、批量应用/取消选择 data-testid=bulk-bar/bulk-status-select/bulk-assignee-select/bulk-apply/bulk-clear/bulk-count）；拒绝时保留选择并显示首条 reason「批量编辑被拒绝：…（未做任何修改）」；成功后清选择重查。

### 教训
1. `updated_at` 带 server 端 `onupdate=func.now()`：flush 后属性过期，pydantic 序列化时触发懒加载报 MissingGreenlet——变更项 flush 后必须 `db.refresh(item)`。
2. 幽灵 id 预检：`ordered = [by_id[i] for i in ids]` 会 KeyError，须 `if i in by_id` 过滤，缺失 id 由逐项预检报 not_found。
3. 测试种 User 后立即建 Project(owner_id=user.id) 会写 NULL——uuid4 主键默认是 flush 时才应用，须先 flush 用户。
4. 无项目事项不能经 API 创建后用于权限测试（seed_user 非成员直接 403），改为直接种库。
5. e2e 批量指派：新项目 owner 不自动写入 project_members（create_project 不建成员行），listMembers 为空——测试需先 GET /auth/me 再 POST /teams/projects/{id}/members。范围外发现：项目创建不给 owner 建成员行，负责人类下拉在全新项目恒为空（未改动，仅记录）。
6. ItemNavigator 批量成功提示须在 `execute()` 重查之后 setNotice（execute 开头 setNotice(null) 会清掉）。
7. WorkItemBrief.test.jsx 的 client mock 需补 filtersApi/searchApi/teamsApi（ItemNavigator 经 WorkItems.tsx 间接 import），且 hoisted 解构须同步扩展。
8. e2e 种事项须显式 type: 'task'（默认类型非 task，type='task' 查询查不到）。

### 自主决策
- 修复版本（fix_version）不支持：模型无该列（任务卡 design 提及但无落点），记为范围外缺口。
- revision 冲突语义：任一项 revision_conflict→整批 409（与 PUT /bulk/status 一致）。
- status+其他字段同批：status 路径 CAS+1 次、字段编辑再+1，共 +2 revision（各操作独立 CAS，客户端按返回值同步）。

### 门禁
BE 全量 3074 passed/111 skipped；ruff clean；pyright 0 errors；PG 全量 104 passed（RDTOOLS_TEST_POSTGRES_URL=postgresql+asyncpg://rdtools:rdtools@127.0.0.1:56432/rdtools_test）；api-types 重生成（BulkEditRequest 进 schema.d.ts）；FE vitest 199 passed；tsc/eslint/build 过（eslint 仅 WorkItems.tsx:176 预存 warning）；E2E search.spec 2/2。

## JR-U08 实施记录（2026-09-29，提交 9f2df19）

### 实施内容
- 后端：notifications.read_at 列（迁移 20260928_0020_notification_read_state，down_revision=20260928_0019）；GET /notifications/unread-count、POST /notifications/{id}/read、POST /notifications/read-all（均 analytics.view / 仅本人）。app/notifications/work_item_events.py（新）：ensure_watch（幂等自动关注）、watcher_ids、channel_enabled（无偏好行=启用；project 专属行优先于全局行；channels 逗号白名单）、notify_users（跳过 actor、偏好过滤）、notify_watchers_of_changes（同事务变更「；」合并单条）。事件接入：create_work_item 自动关注 reporter+owner；update_work_item 指派通知新负责人（exclude mentioned∪new owner，避免双发）+状态变化合并通知（其他字段变更并入消息）；create_comment 评论通知 watcher（排除被提及者，被提及者只收 mention.added 一条）+commenter 自动关注；描述 mention 走 notify_new_mentions（补 related_entity/mention_context）；sprint start/complete 通知成员（complete 先收集成员再删行）。
- 前端：client.ts notificationsApi 加 unreadCount/markRead/markAllRead；Notifications.tsx 重写接真实 API（未读徽标、已读/未读标记、点击 markRead+跳 /browse/KEY）；WorkItemDetailPage 加关注/取消关注按钮+关注人数（watchesApi.check/count/add/remove，best-effort 加载）。
- 测试：backend/tests/test_work_item_notifications.py（9 用例：自动关注/指派/状态/合并/评论+mention 合并/偏好禁用/迭代事件/未读流转）；frontend/e2e/notifications.spec.ts（注册第二用户→A 提及 B→B 看未读→点击跳转）。

### 教训
- async fixture 必须 @pytest_asyncio.fixture；app_client 返回 app 对象需 ASGITransport 包装。
- notify_new_mentions 原缺 mention_context/related_entity 透传（三处调用点补齐）。
- complete_sprint 的 move_unfinished 会删 SprintItem 行，通知成员必须先收集 recipient_ids。
- update_work_item 通用 work_item.updated watcher 通知违背任务卡事件目录且破坏 U02 契约（纯标题修改不应通知）→ 删除，仅保留任务卡目录内事件。
- e2e 注册：email 必须 example.com（.test 被邮箱校验拒绝）；密码须含大写字母+特殊字符。
- backend/rdtools.db（MCP 测试用 dev 库）alembic_version 停在 20260811_0021 但表结构由 create_all 生成（领先 stamp），alembic upgrade head 报 "table test_case_drafts already exists"——为既有漂移，本次仅手工 ALTER TABLE notifications ADD COLUMN read_at 使 MCP 测试可用。

### 自主决策
- 无新 watch 表（模型/API 早已存在），迁移仅补 read_at。
- 指派通知与合并状态通知互斥（exclude_ids 并集），避免同一动作双发。
- watcher 只收任务卡目录内事件（状态变化/新评论/指派/提及/迭代开始完成），普通字段编辑不产生 watcher 通知。

### 门禁
- BE 3082 passed/1 failed→修复 dev 库列后 22/22（test_tool_policy）；全量 3082 passed/111 skipped；ruff clean；pyright 0 errors；MIG 链干净（upgrade head→downgrade 0019→upgrade）。
- FE：tsc/eslint clean；vitest 199 passed；generate:api-types 已重生成；E2E 14 用例（notifications.spec 新增 1 条过；search.spec 首跑因跨 run 数据串扰失败，单独重跑 2/2 过）。

## JR-U09 实施记录（2026-09-29，提交 ee8f464）

### 实施内容
- 配置：app/core/config.py 新增 EmailConfig（smtp_host/smtp_port=587/smtp_tls/smtp_username/smtp_password/smtp_from/app_base_url），Settings.email，env 前缀 RDTOOLS_EMAIL__*。
- 模型与迁移：app/models/email_outbox.py（新，EmailOutbox：notification_id FK SET NULL/recipient/subject/body_html/body_text/status pending|sent|failed/attempts/last_error/next_attempt_at/sent_at，ck_email_outbox_status + ix_email_outbox_due(status,next_attempt_at)）；迁移 20260928_0021_email_outbox（down_revision=20260928_0020）。
- 发件箱：app/notifications/email/ 包——templates.py（中文 HTML+纯文本，[RDTools] {prefix}：{title}，查看详情+通知偏好设置链接，html escape）；outbox.py（is_email_configured=smtp_host∧smtp_from 非空；enqueue_email 与通知同事务入队、同 notification+recipient 去重；due_outbox_rows 按 next_attempt_at）；sender.py（EmailMessage + add_alternative，formataddr From，STARTTLS/可选 login）；worker.py（OUTBOX_MAX_ATTEMPTS=5、退避 30s/2m/10m/30m/1h，process_email_outbox 每行独立 commit，成功也计 attempts；send 经 asyncio.to_thread——关键：同步 smtplib 直接调用会阻塞事件循环，与本进程 asyncio 测试 SMTP 服务器互相死锁直至超时）；email_outbox_loop 在 app/main.py lifespan 启动（工厂名 async_session，finally stop_event.set()+cancel）。
- 事件接线：notify_users 加 email_prefix/email_link（channel_enabled(channel="email") 时 enqueue）；notify_watchers_of_changes 传 /browse/{key}；指派（任务指派）、状态合并（事项更新）、新评论、提及（notify_new_mentions 内联 enqueue）、迭代开始/完成（迭代，/sprints）。
- 管理状态：GET /notifications/email-status → {configured, smtp_host, smtp_from, message:"邮件未配置"/"邮件通知已配置"}，绝不回显密码。
- 测试：backend/tests/test_email_outbox.py（6 用例）：本地 asyncio 迷你 SMTP 服务器（stdlib，无新依赖；RCPT 451 触发 SMTPRecipientsRefused 走重试路径）——发送成功（To/subject 含 指派/body 含 /browse/ 链接/sent attempts==1）、临时失败重试退避（retried/attempts=1/next_attempt_at=+30s→再 process sent attempts==2）、永久失败 5 次后 failed+last_error、请求路径无同步 SMTP（monkeypatch smtplib.SMTP raise，仍产生 pending 行+站内通知）、未配置不入队+email-status「邮件未配置」、配置态 email-status 不含密码。
- 文档：docs/deployment.md 新增 2.6 EmailConfig（邮件通知配置）。

### 教训
- 同步 smtplib 在 async worker 中必须 asyncio.to_thread，否则阻塞事件循环（测试用 asyncio 服务器时表现为 10s 超时、sent=0）。
- process_email_outbox 的 async with session_factory() 会 close 传入 session（expunge 实例）——测试用 _SharedSessionFactory 守卫（__aexit__ 不 close）共享测试 session。
- SQLite round-trip 的 datetime 是 naive，与 aware now 比较需 replace(tzinfo=None)。
- 指派通知在 update 路径（owner 变更）触发；创建时直接带 owner 不通知（U08 既有契约），测试改为创建后 PUT 指派。
- pyright：Result.rowcount 需 cast CursorResult；notify_users 对 project_id None 提前 return。

### 自主决策
- 不引入 aiosmtpd（新依赖），测试 SMTP 用 stdlib asyncio 手写迷你服务器（EHLO/MAIL/RCPT/DATA/QUIT；拒绝走 RCPT 阶段 451）。
- 邮件入队尊重每用户 email 渠道偏好（与站内通知独立开关）；未配置 SMTP 短路不入队。
- worker 成功发送同样递增 attempts（语义=投递尝试次数）。

### 门禁
BE 全量 3089 passed/111 skipped；ruff clean；pyright 0 errors；MIG 链干净（SQLite 空库 upgrade head→downgrade 20260928_0020→upgrade）；相关回归 71 passed（email_outbox/work_item_notifications/mentions/notifications_extra/comments_extra/work_item_status_use_case/sprints_api）；DOC：docs/deployment.md 已更新。


## 2026-09-30 产品范围与计划修订

本轮仅修订文档，没有实现业务任务或完成真实验收。用户确认传统项目、敏捷、看板、迭代、缺陷、报表和自定义工作流为核心，并特别要求工时、人员分配和依赖；明确不需要 JIRA 数据迁移。

保留原任务 ID 和历史状态；新增 R00/R01、PM01–PM05、AI12/AI13、AU01/AU02、Q04 共 12 项计划。JR-J01–J04 标为 out_of_scope，L02 改为新项目采用且只依赖 L01。共 62 项，58 有效，24 待验收、1 实施中、33 未开始、4 范围外、0 已验收。优先级与依赖重排，需求完善/拆分和预算进入首轮。

当前证据：核心后端 186 passed，管理后端 41 passed，前端 34 passed；模型配置加载成功，不进行 LIVE。源码发现样例兜底、工时范围与值校验、依赖写权限/循环及甘特独立模型，作为任务线索，尚未新增负向复现。完整命令和未验证范围见 [本轮报告](../../verification/2026-09-30-product-planning-baseline.md)。没有运行全量、迁移、PG、E2E 或团队试点。

文档：新增产品范围、当前差距、文档入口、ADR-0015、基线和同源任务生成脚本；更新计划/验收/交接、README、领域定位、架构、API 与使用部署文档。44 个旧文件移至归档，保留原差距快照和历史证据、修复本地链接。既有业务文件、数据库备份和 .env 保留；未执行 Git 提交。

## 2026-09-30 测试性能排查与修复

按用户要求排查测试缓慢。确认共享 SQLite fixture 每条测试重复建立 105 张表、SSE 重连 HTTP 测试等待无限流、本地 SMTP 的默认 EHLO 名称触发每次约 5 秒的工作站 DNS 查询。分别改为空结构模板复制到独立内存库、测试订阅返回预期两条后结束并加整体请求超时、测试 SMTP 显式使用固定主机名；未改变生产行为。

验证脚本增加 `--gates`、参数校验、逐门禁及总耗时，PG 输出实时显示并保留失败码。默认仍运行全部门禁，定向运行明确标为部分验证。新增数据库提交/DDL 隔离、禁止环境 DNS、门禁选择与失败码回归。

相同 41 个管理测试从 4.75 秒降到 0.93 秒；邮件测试从 6 条 40.77 秒降到含新增回归的 7 条 0.62 秒；项目流 5 条 0.41 秒；相关回归 22 条通过。稳定运行 BE 门禁：3098 passed、7 failed、111 skipped，pytest 177.63 秒，脚本 184 秒。7 个失败均在性能修改前出现；未把失败改为跳过。前端全量 199 passed，5.52 秒。TYPE 通过，LINT 因已有业务文件未使用导入失败；本轮测试文件 Ruff 通过。其余完整门禁未运行，未更新任务为已验收。

完整证据、剩余迁移耗时及操作限制见 [测试性能报告](../../verification/2026-09-30-test-performance.md)。未执行 Git 提交。

## 2026-10-01 产品范围实施与工程验证

### 实施

- 完成产品范围内的主要工程能力：统一事项和自定义工作流、项目计划/时间线、人员容量与工时、依赖约束和管理报表；补齐创建、审阅、采纳等需求 AI 草稿流程及项目级功能/预算控制、AI 报告和项目助手；完成 Git 事项关联与受控 AI 自动化规则和运行记录。自动化 AI 草稿规则保持默认停用，启用前展示项目范围、预算和审阅人说明，运行结果只写待审阅草稿。
- 新增固定合成评测集和 `evals.features.runner`：创建、完善、拆分各 20 条，共 60 条；报告每例自动检查结果和人工审阅状态。`stub` 结构检查加入 `verify-all.sh` 的 EVAL 门禁及 CI。生成物为 [2026-10-01 AI 需求评测报告](../../verification/2026-10-01-ai-feature-evals.md)。
- 更新产品差距分析、计划状态、用户/API 文档与本执行记录；任务卡从同源 JSON 重新生成。当前 45 ready_for_acceptance、11 in_progress、2 todo、4 out_of_scope，0 accepted。JIRA 导入仍为范围外。
- 修复自动化页面 E2E 暴露的问题：规则页项目下拉框添加可访问名称，测试改为定位该下拉框，避免误操作应用顶栏项目切换器；新建规则表单的文字标签关联到对应输入控件。

### 验证结果

- 后端全量：3180 passed、112 skipped；覆盖率门禁：98 passed、93.23%。Pyright 0 errors，Ruff 通过。
- 迁移：空库 upgrade/check/downgrade/upgrade 通过；PostgreSQL 测试 105 passed。
- API 类型生成无漂移；前端单测 230 passed，lint、类型检查和生产构建通过。
- 完整 E2E 当前套件 28/28 通过一次，包含管理报表、工时、负荷、时间线、通知、实时协作、AI 草稿和自动化等旅程。
- EVAL stub 60/60 样本通过自动检查。数据为合成数据，60 条人工语义复核均待办；未调用真实模型，费用和真实质量未知。
- `render-tasks.py --check` 检查 62 张任务卡及依赖顺序通过。

上述门禁通过多次定向与单项运行完成，并非单次完整 `verify-all.sh` 全门禁运行。剩余工作：配置模型评测及人工语义审阅，Q01 完整角色矩阵，Q02 PostgreSQL 性能基线，Q03 再完成两次连续完整 E2E；Q04 和 JR-L01/L02 仍须人工/团队验收。工程测试不代表产品部署、试点或团队正式采用。未执行 Git 提交。

## 2026-10-01 验收准备补充：性能基准与连续 E2E

- JR-Q02 新增 `backend/scripts/seed_perf.py` 和 `backend/scripts/benchmark_core.py`。合成用户、项目、事项、迭代、容量和工时都在单个 PostgreSQL 事务中创建并回滚；覆盖 RQL、500 卡片活动迭代看板、400 卡片 Backlog、事项详情/排序、人员负荷和管理报表。脚本分别记录 first-hit、20 次 warm 样本的 P50/P95 与 SQL 查询数，并强制核验 RQL 页数和看板/Backlog 数量。
- 实测命令：`RDTOOLS_DATABASE__URL=<local PostgreSQL test database> uv run python scripts/benchmark_core.py --projects 5 --items 5000 --sprints 20 --iterations 20`。主机 macOS 27.0.1 arm64/10 logical CPUs/24 GiB；PostgreSQL 17.10；数据 5 项目、5000 事项、20 迭代、5000 工时。所有 7 项 P95 均达到计划测试档目标，详见[性能报告](../../verification/2026-10-01-core-performance.md)和[原始数据](../../verification/2026-10-01-core-performance.json)。这是单并发本机直接 handler 测量，不是目标团队规模或生产基准；团队预期一年数据规模仍未知，试点前需补测。
- 排序基准首次连续将同一事项插到同一锚点，触发反复重排，暴露了基准样本偏差；改为在相邻锚点间交替定位后，20 次 warm 排序 P95 28.86 ms、最大 23 SQL queries，达到目标。应用排序逻辑未修改。
- 修复并稳定自动化规则 E2E 后，完整 Playwright 套件连续三次各 28/28 通过。JR-Q03 状态更新为 `ready_for_acceptance`；JR-Q02 5,000 事项工程档通过并更新为 `ready_for_acceptance`，试点规模测量仍作为后续条件。
- 性能脚本 Ruff 与 Pyright 定向检查通过。任务卡重新渲染后 `render-tasks.py --check` 通过：62 张任务卡、58 项有效任务。

本补充后状态：47 ready_for_acceptance、9 in_progress、2 todo、4 out_of_scope、0 accepted。仍在制的工程任务是完整角色 × 接口矩阵和配置模型评测/人工语义审阅；Q04、L01/L02 需要评阅人及团队验收。真实模型调用未运行。未执行 Git 提交。

## 2026-10-01 权限矩阵与后端回归补充

- JR-Q01 的核心矩阵新增并验证六类身份：项目负责人、非成员、只读成员、普通成员、项目管理员、全局管理员。读断言覆盖项目与事项详情/编号、里程碑、迭代与看板、容量、时间线、RQL/导出、工时、依赖、评论、附件、实时事件、甘特时间线和管理报表/迭代报表；写断言覆盖事项创建/编辑/排序/批量、里程碑、工时增删改、评论提及及修改/删除、依赖、容量、附件上传，以及需求创建/完善/拆分草稿。矩阵检查非成员 RQL/导出不泄漏事项，并检查项目成员看不到跨项目依赖目标。
- 验证：`uv run pytest -q tests/test_permission_matrix.py` 为 2 passed；`uv run ruff check tests/test_permission_matrix.py`、`uv run pyright tests/test_permission_matrix.py` 均通过。后端全量门禁新增结果 3182 passed、112 skipped（182.61 秒）；PostgreSQL 门禁 105 passed（137.33 秒）。后端输出 3 条既有 RQL `datetime.utcnow()` 弃用警告，PostgreSQL 输出同处 4 条；无测试失败。
- JR-Q01 更新为 `ready_for_acceptance`，不代表权限任务已获验收人签署。当前状态为 48 ready_for_acceptance、8 in_progress、2 todo、4 out_of_scope、0 accepted；配置模型评测、60 条样本语义复核和团队试用仍未完成。JIRA 数据导入仍在范围外。未执行 Git 提交。
