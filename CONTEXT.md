# RDTools Domain Glossary

Source of truth for ubiquitous language. Implementation-free. When a term is
used differently in code or docs, this file wins; raise it and update it.

## Product Identity

### RDTools (canonical positioning)
RDTools is an internal-first AI-native R&D delivery platform. It is NOT
positioned as a Jira/Confluence/GitLab clone for the open market. Its job is to
be the internal operating system for R&D work intake -> delivery, with AI agents
and MCP as the differentiating spine.

- Primary buyer: the org running it (internal), not a SaaS marketplace.
- Differentiator vs Jira: agentic workflows, MCP tool bus, traceability matrix,
  DORA/insights baked in. NOT feature parity.
- What "bu qi Jira cha ju" means here: close the gaps that block daily internal
  usability or weaken the AI-native thesis. NOT replicate Jira's commercial
  surface area (marketplace, multi-tenant SaaS, service desk product).

### Conflicting historical statements (deprecated)
- docs/plans/2026-06-18-ai-era-gap-analysis.md framed RDTools as a "light
  Jira+Confluence+GitLab for <=20-person teams". Narrower than the canonical
  positioning above; should not drive prioritization on its own.
- docs/jira-comparison-analysis.md (the source of the 28-item P0-P3 list) was
  written as a feature-parity audit and does NOT encode the B+C product thesis.
  Items must be re-filtered through the canonical positioning before adoption.

## Glossary (terms introduced by ADR-0002)

- **AgentError**: typed exception carrying `code` + Chinese-readable
  `user_message`. Thrown explicitly at `_prepare_workspace` (clone failure)
  and `call_tool` (tool timeout); other exceptions classified by a
  service-layer fallback. NOT a cross-cutting abstraction -- only the two
  user-actionable boundaries raise it.
- **AgentRun.workspace_path**: nullable column persisting the per-run
  sandbox clone path so resume bypasses the in-memory
  `AIService._code_workspace_cache`. Set when `ApprovalRequired` is caught.
- **AgentRun.error_code**: nullable column storing the `AgentError.code`
  when a run fails. Values: `sandbox_clone_failed` / `tool_timeout` /
  `provider_auth` / `llm_unavailable` / `unknown`.
- **ApprovalRequest.entity_id (for agent runs)**: set to `run.id` when the
  approval gates an agent tool (`open_pr`), so `decide_approval` can find
  and resume the run. Column already existed; ADR-0002 makes it
  load-bearing for agent runs.
- **Suspended-step resume**: on approval, only the paused tool step
  (`open_pr`) re-executes via `call_tool`; the LLM/runtime is NOT
  re-invoked. Approval authorizes a specific PR, not a fresh plan.
- **TTL sweeper**: `app/scheduler/` job that reclaims `workspace_root/run-<uuid>/`
  directories. 24h approval window for pending approvals; 1h observation
  window after a run reaches terminal state. Stale pending approvals are
  auto-rejected and their runs marked `failed`.

## Decision Log

> Canonical decisions are now codified in [ADR-0001](docs/adr/0001-agent-native-roadmap.md) (strategy, accepted 2026-07-28) and [ADR-0002](docs/adr/0002-agent-run-resume-and-approval-closure.md) (slice resume refinement, accepted 2026-07-28).
> The log below is the grilling-session provenance; where it conflicts
> with ADR-0001 or the Implementation Status section below, ADR-0001 +
> implementation wins.
- 2026-07-28 - **Slice resume refinement (ADR-0002)**. Five decisions close the
  approval -> resume loop left open by ADR-0001's slice: (1) resume is a
  suspended-step replay -- only the paused `open_pr` step re-runs, no LLM
  re-invocation; (2) `AgentRun.workspace_path` persists the clone path so
  resume doesn't lose in-sandbox edits; (3) a TTL sweeper in `app/scheduler/`
  reclaims workspaces (24h approval window, 1h post-terminal observation
  window) and auto-rejects stale pending approvals; (4) `AgentError` +
  `AgentRun.error_code` classify failures (`sandbox_clone_failed` /
  `tool_timeout` / `provider_auth` / `llm_unavailable` / `unknown`) with
  Chinese-readable messages, thrown at two boundaries and classified by a
  service-layer fallback; (5) resume failure sets the run `failed` but
  leaves the approval `approved` -- authorization is irreversible intent,
  execution can fail. "Failed-run rerun entry" is a thicken candidate.
- 2026-07-28 - `decide_approval` guarded by an optimistic lock
  (`UPDATE ... WHERE status='pending' RETURNING *`); only the winning
  request proceeds into resume and `trigger_automations`. Textbook pattern,
  not ADR-level. Also deduplicates automation firing on double-click.
- 2026-07-28 - Positioning confirmed as B + C: internal R&D tool AND AI-native
  new category. NOT a Jira commercial competitor (option A rejected).

### Canonical priority source
- CANONICAL: docs/plans/2026-06-18-ai-era-gap-analysis.md (AI-era benchmark).
  The real gaps are Agentic, Context (vector index/codebase graph),
  Spec->PR loop, Human-in-the-loop tied to agents, proactive insights.
- REFERENCE ONLY: docs/jira-comparison-analysis.md (28-item P0-P3 list).
  Cherry-pick from it; do NOT treat it as a roadmap. Many of its items
  (TOTP, i18n, plugins, multi-tenant, service desk) are not priorities
  under the B+C thesis.

## Verified State (2026-07-28)

### Pre-slice baseline (start of session)
NOTE: docs/plans/2026-06-18-ai-era-gap-analysis.md was materially stale. At the
start of the session the codebase reality was:

- Business Agent (`backend/app/ai/agents/`): real ReAct runtime, **17 tools**,
  persisted runs/steps, HITL wired to ApprovalRequest + audit_logs. Frontend
  `AIAgent.jsx` was request/response (no streaming).
- Coding Agent (`backend/app/code_agent/`): real ACP (JSON-RPC) client for
  Claude Code / Codex CLI over stdio + SSE. `CodingAgentRun` model persists
  events. No frontend wiring. **Disconnected** from the business agent.
- Real gap #1: two agent systems did not unify — could not do
  "requirement -> plan -> code -> PR" end-to-end.
- Real gap #2: business agent had NO code-mutation tools (no git, no file
  read, no run_command, no PR). Multi-step ReAct dead-ended at work-item CRUD.
- Real gap #3: no streaming UX for agent runs.
- Real gap #4: code_agent had no UI surface.
- approvals/audit/HITL: actually wired (canonical doc was wrong here).

### Approval diff rendering — DONE (2026-07-29)

Users used to approve agent `open_pr` requests blind: the `ApprovalRequest`
stored flattened text (`工具: open_pr\n参数: {...}\n推理: ...`) with no diff
or changed-file context, and `Approvals.jsx` rendered it as a single `<p>`.
Closed by a structured-payload slice (no new infra):

- Migration `20260729_0019` adds `approval_requests.payload_json Text null`.
- `ApprovalRequest.payload_json` + `.payload` property (parses JSON).
- `ApprovalResponse.payload: dict | list | None` exposes it to the frontend.
- `_drive_existing_run` (ApprovalRequired branch) resolves the sandbox
  workspace (cache-first, project_id fallback), runs `git status --porcelain`
  + `git add -A` + `git diff --cached --no-color`, and stores
  `{tool, arguments, thought, changed_files, diff}` as `payload_json`.
- `Approvals.jsx` renders `AgentPayloadPanel` (changed files list, colorized
  unified diff in a `<pre>`, agent reasoning callout) when `payload` is
  present. Non-agent approvals fall back to the plain description path.
- **Resume robustness fix.** `resume_agent_run` now reads the paused
  `open_pr` arguments from the structured payload first, falling back to
  the text parser only for approvals created before the column existed.
  This closes the fragility ADR-0002 decision 2 explicitly rejected (parsing
  control data out of display text). Covered by
  `test_resume_prefers_structured_payload_over_text`.
- Tests: 911 passing (910 + new resume-payload regression).

### Implementation Status — ADR-0001 vertical slice LANDED (2026-07-28)

All four "real gaps" above are closed by the slice. Current verified state:

- **Agent unification (gap #1, #4) — DONE.** `drive_coding_agent` is registered
  in `AGENT_TOOLS`; the business agent delegates coding work to the ACP coding
  agent inside the sandbox. The coding agent's UI surface is the business
  agent's UI (`AIAgent.jsx`).
- **Code-mutation surface (gap #2) — DONE.** Tool table is now **25 tools**
  = 17 business + 6 read primitives (`read_file`, `list_directory`,
  `search_code`, `get_git_status`, `get_diff`, `run_tests`) +
  `drive_coding_agent` (mutating, no approval — sandbox-isolated) + `open_pr`
  (mutating, `requires_approval=True` — the single hard gate).
- **Streaming UX (gap #3) — DONE.** `AgentRuntime.run_events` is an async
  generator; `AgentService._drive_existing_run` broadcasts each event on the
  run's `EventStreamService` channel; `GET /api/v1/ai/agents/runs/{id}/stream`
  is an SSE endpoint; `AIAgent.jsx` subscribes via `EventSource` and renders
  `liveSteps` live with a terminal-status sync.
- **Sandbox hardening — DONE (slice + thicken step 1).** Both local-path and
  remote-URL repos clone into `workspace_root/run-<uuid>/`; `git remote remove
  origin` runs after clone. Verified: `open_pr` commits on a branch inside the
  clone and cannot push back.
- **E2E proof.** Real HTTP run against uvicorn: `POST /run` → 201 → SSE
  subscription receives runtime events → `GET /runs/{id}` returns final state.
  Unit tests (`tests/test_agent_slice_e2e.py`) cover the happy path, the
  approval gate on `open_pr`, and the no-approval execution of
  `drive_coding_agent`. 904 tests pass (723 backend + 181 mcp).

## Decision: agent unification + sandbox
- 2026-07-28 - 统一方案选 (a): 围绕业务 Agent (ai/agents/runtime.py) 统一。
  code_agent/ 降格为业务 Agent 的一个工具 (drive_coding_agent)。
  理由: 业务 Agent 已具备 HITL + 审计, 是天然的外层治理; ACP 只是执行力。
- 2026-07-28 - drive_coding_agent 审批粒度: 按 PR (option i)。
  编码 Agent 在沙箱内自由跑, 仅在"开 PR"节点 requires_approval=True。
  理由: 治理粒度 = 价值产出粒度; 保留多步试错的核心价值。
- 2026-07-28 - 硬前置: 沙箱必须真隔离。

### 已核实 (历史, 2026-07-28 grilling 时): 沙箱不达标
> **RESOLVED.** 见上下文 Implementation Status。本地路径现在也走独立克隆 +
> `git remote remove origin`，与远程 URL 路径统一于 `_prepare_workspace`。

原始记录（保留以供追溯）：当时 `code_agent/service.py:_prepare_workspace`
的本地目录路径 "operates in place"，编码 Agent 直接读写真实仓库工作目录，
违反硬前置。grilling 时列为 "(i) 方案落地前必须先补" 的阻断项。

## Decision: sandbox strategy
- 2026-07-28 - 沙箱策略选 (beta): 本地路径也强制走独立克隆到
  workspace_root/run-<uuid>/, 与远程 URL 路径统一。用 git clone --local
  --no-hardlinks。两条路径合并为一条 _prepare_workspace。
- 2026-07-28 - 加固: 克隆后 git remote remove origin, 禁止 Agent 直接 push
  回源仓库。PR 必须走 RDTools 自己的 open_pr 工具。
- (gamma) 容器隔离留作未来选项, 当前不引入 Docker 依赖。

### 搜索/流式现状核实 (2026-07-28)
- search/service.py 已支持 PostgreSQL tsvector + SQLite FTS5 + ILIKE 三级回退,
  并已接入 EmbeddingService 做 semantic rank。canonical doc 说的"仅 ILIKE"
  已过时。
- events/router.py 已有 StreamingResponse SSE 端点。
- ai/agents/ router streaming endpoint + AIAgent.jsx EventSource — DONE.
  See Implementation Status above. (Historical: at grilling time this was a
  real gap; the SSE endpoint and EventSource subscription landed with the slice.)

## Decision: business-agent tool surface (Branch A)
- 2026-07-28 - 抽象层次选 (r) 混合派:
  * 读侧给原语 (低风险, 无 approval)
  * 写/执行侧只给大颗粒 (治理边界 = 价值产出单元)
  * 理由: 固化 (a) 方案的角色分工——业务 Agent 是规划者+监督者,
    编码 Agent 是执行者。给写原语会让业务 Agent 绕过编码 Agent,
    退化回"一个大 Agent 啥都干"。

### 最小工具集 (新增 7 个, 加入现有 17 个业务工具)
读侧 (只读, 无 approval):
- read_file          读仓库文件内容
- search_code        在代码库搜 (grep/正则)
- list_directory     列目录树
- get_git_status     看 worktree 状态
- get_diff           看当前改动
- run_tests          白名单命令 (pytest/npm test/go test 等), 归读侧
                     语义=收集信息, 不改 worktree
执行/写大颗粒:
- drive_coding_agent 起 ACP 会话, 委托编码任务 (含跑测试)
交付:
- open_pr            requires_approval=True (对应 ADR-0001 决策 3: 按 PR 审批)

### 明确砍掉的
- run_command        不开放任意 shell (攻击面太大)
- write_file/edit_file  不暴露; 改代码统一走 drive_coding_agent
- commit             不暴露; 交付统一走 open_pr

## Decision: agent streaming UX (Branch B)
- 2026-07-28 - 流式粒度选 (II): 每步 ReAct 事件 (thought/tool/observation/
  error/awaiting_approval) 作为独立 SSE 事件推送。不流 token (III 过度工程)。
- 2026-07-28 - 后端 ReAct 循环重构为 async generator, 每步 yield 事件。
- 2026-07-28 - 传输机制选 (P): 复用现有 events/service.py 的 EventStreamService
  (进程内 asyncio.Queue pub/sub)。前端 EventSource 订阅
  /api/v1/ai/agents/runs/{run_id}/stream。
  理由: 零新基建; 当前单 worker 部署下进程内 pub/sub 够用。

### 升级触发器 (硬约束)
当且仅当以下任一发生, 必须把 EventStreamService 的 broadcast 换成 Redis pub/sub
(接口不变, 调用方零改动):
- 部署变成多 worker / 多实例 (uvicorn --workers N, 或 K8s 多 pod)
- 独立进程需要消费 Agent 事件 (如 insight worker 订阅做异常检测)
在那之前, 引入 Redis 是 YAGNI。

## Decision: context / codebase understanding (Branch C)
- 2026-07-28 - C 分支收敛到只做 10c (codebase 语义索引)。
  10a (业务实体向量库) 不补: 现有即时 embedding rerank 对内部规模够用,
  引入向量库是 YAGNI。
  10b (AI 全局记忆) 不补: agent_runs 表已持久化 thought/tool/observation,
  "记忆"=查历史 run; 先用 project_id+时间倒序的简单 recall。
- 2026-07-28 - 10c 方案选 (X): 给 Agent 读原语, 让它 ReAct 自己探查代码库。
  零基建。与 SOTA 编码 Agent (Cursor/Claude Code/Codex) 工作方式一致。
  推论: ADR-0001 决策 7 的读原语 (read_file/search_code/list_directory) 已覆盖 10c。
  C 分支闭合于零新基建。
  (Y) tree-sitter graph 和 (Z) code embedding 留作未来升级路径,
  触发器: 探查成本成为 Agent 实际瓶颈时再考虑。

## Decision: port no-mistakes gate mechanism (Branch F, 2026-07-29)

Source: <https://github.com/kunchenguid/no-mistakes> — a local-first code gate
that runs a fixed pipeline (intent/rebase/review/test/document/lint/push/pr/ci)
and only forwards a branch after every check passes. Each step emits structured
Findings (`severity in {error, warning, info}` x `action in {no-op, auto-fix,
ask-user}`) that drive the human-vs-machine split.

### What we are NOT porting (and why)
- **(alpha) the whole 9-step pipeline.** It is Go, it is heavy infrastructure,
  and no-mistakes is a personal local CLI. RDTools is an internal platform
  whose business-agent output is not always code. Violates ADR-0001 decision 8
  ("slice stays thin, no new infrastructure") and the B+C positioning.
- **(epsilon) just the philosophy.** No verifiable artifact.
- The CI-monitor and real-GitHub-push steps. ADR-0001 already records those as
  thicken items on `open_pr`; they are out of scope for this slice.

### What we ARE porting (the β+γ+δ vertical slice)
- **(beta) Finding data model.** A structured `Finding {severity, action, file,
  line, description, category}` carried on the approval payload, classifying
  each review/test/lint result into `auto-fix` (mechanical), `ask-user`
  (human judgment), or `no-op` (informational).
- **(gamma) Independent review pass.** A new agent tool (`review_diff`) that
  runs an AI review of the sandbox diff in the **existing per-run worktree**
  (the adversarial-isolation premise no-mistakes requires is already met by
  ADR-0001 decision 4's `git remote remove origin` clone). It emits Findings;
  it does NOT mutate code in the slice (auto-fix is a thicken item).
- **(delta) Gate semantics.** `open_pr`'s approval is no longer a bare
  approve/reject: the approval payload carries the Findings list, and any
  `error`-severity `ask-user` Finding blocks auto-approval. The reviewer
  sees the Findings panel and decides per-finding.

### Open grilling questions (resolved inline as Q1..Qn below)
- Q0 RESOLVED: β+γ+δ combination.
- Q0 RESOLVED: β+γ+δ combination.
- Q1 RESOLVED: Finding producer = (II) independent review pass. A new
  `review_diff` agent tool runs an AI review of the sandbox diff using an
  **independent LLM invocation** — it does NOT inherit the business agent's
  ReAct dialogue/thought chain, only receives the diff + review instructions.
  Rationale: this is the core of no-mistakes' value ("authors are biased
  toward their own work"). A stronger isolation (separate process / separate
  model) is over-engineering for the slice; no-mistakes itself only enforces
  session-level separation, not process-level. `Finding.source` enum in
  RDTools: `agent` (produced by review_diff) / `user` (added by the approver
  in the UI). No third role.
- Q2 RESOLVED: Finding schema = 6 fields, trimmed from no-mistakes' 10.
  ```python
  class Finding(BaseModel):
      severity: Literal["error", "warning", "info"]
      file: str
      line: int = 0
      description: str
      action: Literal["no-op", "auto-fix", "ask-user"] = "ask-user"
      source: Literal["agent", "user"] = "agent"
  ```
  Dropped: `ID` (no per-finding TUI action in the slice), `UserInstructions`
  (description already carries it when source=user), `ReviewScope` (serves
  no-mistakes' multi-step pipeline; RDTools has one review step),
  `Category` (only meaningful for a combined doc+lint pass). `action` keeps
  the 3-value enum to stay forward-compatible with future auto-fix, but the
  current gate reads only the binary condition "any non-`no-op` finding".
  Findings are NOT a separate table — stored as `payload_json.findings[]`
  on the ApprovalRequest (same payload that already carries diff/changed_files).
  Rationale: a Finding's lifecycle = the approval's lifecycle; no
  cross-approval query need. Matches no-mistakes itself (findings live as a
  JSON column on the run, not a separate table).
- Q3 RESOLVED: gate semantics.
  - Q3a: enforcement point = **(p2) runtime-level hard injection**. When
    `open_pr` hits the `requires_approval` branch, `AgentRuntime` first
    auto-invokes `review_diff` to collect Findings and attaches them to the
    `ApprovalRequired` payload. The business agent never schedules review
    itself — review is part of the gate, not a tool the agent orchestrates.
    Aligns with no-mistakes' "the pipeline's shape stays fixed and is not a
    configuration surface". Rejected (p1) implicit-error (agent-hostile),
    (p3)/(p4) voluntary (not a gate).
  - Q3b: release condition = **(c1) any non-`no-op` Finding → human approval
    required; all `no-op` → human approval still required, but payload is
    marked `auto_approvable=True` as a recommendation signal**. No automatic
    release: unlike no-mistakes (which has CI as a backstop), RDTools has no
    CI monitoring in the slice, so the human remains the last gate and
    auto-release has asymmetric risk. `auto_approvable` is advisory only.
- Q4 RESOLVED: review_diff prompt + Finding parsing.
  - Review prompt: a dedicated system prompt that instructs the LLM to act as
    an **adversarial reviewer** of the diff (not the author), output strictly
    structured JSON `{findings: [...]}`. The prompt feeds ONLY the diff + file
    list + change title — never the business agent's thought/observation chain
    (this is the Q1 independence guarantee, enforced at prompt construction).
  - Output parsing: LLM returns JSON; we validate each item against the 6-field
    Finding schema. Malformed output → a single `info`-severity Finding with
    description "review 输出无法解析" + `action: ask-user`. Fails open to the
    human (no silent skip), matching no-mistakes' "unclassifiable finding
    fails closed to the human".
  - Severity/action mapping is the LLM's judgment, not a rule engine: the
    prompt gives the definitions and asks the model to classify each finding.
- (subsequent decisions to be appended as they are made)

### Implementation Status — Branch F LANDED (2026-07-29)

The β+γ+δ slice is landed and verified:

- **(β) Finding model** — `app/ai/agents/findings.py`. Pydantic `Finding`
  (6 fields, trimmed from no-mistakes' 10) + `parse_findings_json` parser
  robust to prose/code-fences/garbage (fails open to a single info finding).
  `FINDINGS_SCHEMA_INSTRUCTIONS` is the central prompt block shared between
  the parser and review_diff so the LLM output format and the parser stay
  in lockstep. NOT a separate table — Findings live as
  `payload_json.findings[]` on the ApprovalRequest.
- **(γ) Independent review pass** — `app/ai/agents/review_diff.py`.
  `run_independent_review(svc, project_id, title, body)` builds messages
  from scratch feeding ONLY the diff + file list + title (never the
  business agent's ReAct chain — the Q1 independence guarantee), calls
  `provider.chat_completion` once, parses findings. NOT registered in
  AGENT_TOOLS — invoked internally by the gate, not scheduled by the agent.
- **(δ) Gate semantics** — `runtime.py`: the `open_pr` approval branch
  auto-runs `run_independent_review` BEFORE raising `ApprovalRequired`,
  attaching `{findings, auto_approvable}` to `ApprovalRequired.extra_payload`.
  `service.py` merges `extra_payload` into `payload_json`. Release
  condition (Q3b, c1): any non-`no-op` finding → human approval required;
  all `no-op` → `auto_approvable=True` advisory signal but human still
  approves (no auto-release — RDTools has no CI backstop in the slice).
- **Frontend** — `Approvals.jsx` `FindingsPanel` renders each finding with
  severity-colored badge (error/red, warning/amber, info/gray), file:line,
  action label, and an `auto_approvable` / "N 项需人工判断" badge.
- **Tests** — `test_findings.py` (10 parser unit tests) +
  `test_agent_slice_e2e.py` (+3: injection into approval, auto_approvable
  when all no-op, service persists findings in payload_json). 924 passing.

**Thicken candidates (NOT in this slice):**
- Auto-fix executor: `action: auto-fix` findings currently behave identically
  to `ask-user` (both pause for human). A thicken executor would apply
  mechanical fixes (lint/format) automatically, matching no-mistakes.
- Per-finding approval (no-mistakes' TUI lets the user act on each finding
  individually). Current gate is whole-PR approve/reject.
- Real LLM review quality validation: the slice proves the wiring; prompt
  tuning needs real-world review runs.

### Thicken items closed (2026-07-29)

- **error_code frontend UX — DONE.** `AgentRunResponse` schema now exposes
  `error_code`. `AIAgent.jsx` SSE error handler stores it on the run; the
  answer panel renders a red-tinted block for failed runs plus a
  differentiated Chinese guidance callout (`ERROR_CODE_GUIDE`) mapping each
  code (`sandbox_clone_failed` / `tool_timeout` / `provider_auth` /
  `llm_unavailable` / `unknown`) to a concrete next action.
- **SSE resume sync — DONE.** When a run pauses at `awaiting_approval`, the
  SSE stream closes. `AIAgent.jsx` now starts a lightweight 4s poller
  (`startPolling`) via `GET /runs/{id}`. Once the run leaves
  `awaiting_approval` (resumed after approval on the Approvals page), the
  poller syncs `selected` + `liveSteps` and stops. Eliminates the "stuck on
  awaiting_approval until manual refresh" gap.

## Decision: Jira 28-item list filtering (Branch E)
- 2026-07-28 - 过滤标准: B+C 定位下, "为 SaaS 商业产品存在"的功能砍;
  "内部工具每天用得着"的留; "SOTA 已给出更好答案"的砍。

### 保留 (路线图补充项, 5 项)
- API 限流 (open_pr/drive_coding_agent 暴露后更急需)
- 实时通知推送 (ADR-0001 决策 6 SSE 基建的同一管道)
- 异步任务队列 (Agent 长任务后台跑, _LIVE_RUNS 模式正式化)
- Redis 缓存层 (ADR-0001 决策 6 的多 worker 升级触发器)
- Docker 部署 (沙箱容器化路径 + 部署基建)

### 降级 (痛点驱动, 不主动做, 5 项)
- 用户信息硬编码 bug (低 effort 随手修)
- 全文搜索升级 (已部分完成, 边际收益低)
- 移动端响应式 (桌面优先)
- 深色模式
- 看板增强

### 砍掉 (explicit no-s, 17 项)
- 双因子认证 TOTP / 密码策略 (内部工具, SSO 域已保障)
- 高级查询语言 JQL (ADR-0001 决策 5/7: Agent 自然语言 + 读原语 = 新 JQL)
- 工作流可视化编辑器 (内部工作流稳定后少改)
- 国际化 i18n (内部单组织, 硬编码中文正确)
- 依赖关系可视化 (ADR-0001 决策 7: grep + Agent 探查覆盖)
- 跨项目路线图 Portfolio (规模不到, YAGNI)
- SLA 管理 / 客户门户 Service Desk (B+C 排除 Service Desk)
- 邮件集成 (飞书/钉钉已有)
- 插件系统 / 多租户 / SAML SSO (SaaS 商业产品范畴)
- Grafana Dashboard 预配置 (运维一次性活)
- PWA (内部桌面工具)
- GDPR 合规 (内部单组织无义务)
- IDE 插件 (MCP Server 是更强答案)
- 数据归档 (规模不到)
