# ADR-0001: Agent-Native Roadmap supersedes the Jira parity and AI-era gap lists

Status: accepted (2026-07-28); **vertical slice implemented** (see "Implementation Status" below); positioning partially superseded by [ADR-0014](0014-jira-replacement-core-with-embedded-ai.md) (2026-09-28)

## Context

The original comparison and gap lists below are now in [the archive](../archive/README.md). Their paths describe the historical decision inputs, not active execution locations. Current scope is supplemented by [ADR-0015](0015-basic-project-management-and-no-jira-import.md).

RDTools carried two competing strategy docs:

- `docs/plans/2026-06-18-ai-era-gap-analysis.md` — re-positions RDTools against
  AI-era benchmarks (Cursor/Devin/Linear), names Agentic / Context / Spec->PR as
  the real gaps.
- `docs/jira-comparison-analysis.md` (2026-06-20) — a feature-parity audit
  against Jira, producing a 28-item P0-P3 list (TOTP, i18n, plugins,
  multi-tenant, service desk, ...).

Code inspection on 2026-07-28 showed both docs are materially stale, and the
two docs disagree with each other and with the codebase. We confirmed the
product positioning is **internal-first AI-native R&D platform** (B+C), NOT a
Jira commercial competitor. Under that positioning, the Jira parity list is a
reference checklist, not a roadmap.

## Decision

1. **Canonical priority source**: the AI-era gap analysis (2026-06-18) is the
   spirit; the Jira comparison is reference-only. Both are superseded for
   prioritization by this ADR.
2. **Agent unification (option a)**: collapse the two agent runtimes
   (`ai/agents/` business agent + `code_agent/` ACP coding agent) into ONE
   around the business agent. The coding agent becomes a tool
   (`drive_coding_agent`) the business agent invokes. The business agent owns
   HITL + audit (it already does); ACP is execution-only.
3. **Approval granularity = per PR (option i)**: `drive_coding_agent` runs free
   in a sandbox; `open_pr` is the single hard gate with `requires_approval=True`.
4. **Sandbox (option beta)**: local-path repositories must also clone into a
   per-run working copy under `workspace_root/run-<uuid>/` (unifying with the
   remote-URL path). After clone, `git remote remove origin` — Agent may never
   push back to the source repo. PRs go only through `open_pr`.
5. **Business-agent tool surface (option r, hybrid)**: read primitives
   (`read_file`, `search_code`, `list_directory`, `get_git_status`, `get_diff`,
   `run_tests` whitelisted) are exposed directly; write/execute surface is ONE
   coarse tool (`drive_coding_agent`) plus `open_pr`. No `run_command`,
   no `write_file`/`edit_file`, no `commit` — those live inside
   `drive_coding_agent`.
6. **Streaming (option II)**: stream per-step ReAct events (thought/tool/
   observation/error/awaiting_approval). ReAct loop refactored to async
   generator. Transport = reuse existing `events/service.py:EventStreamService`
   (in-process `asyncio.Queue` pub/sub). No token streaming.
7. **Codebase understanding (option X)**: no pre-built index. Agent explores via
   read primitives at runtime, same as Cursor/Claude Code/Codex. Branch C
   closes at zero new infrastructure.
8. **Roadmap ordering = hybrid (vertical slice first, then thicken)**:
   - Slice: sandbox + `drive_coding_agent` + `open_pr` + per-step event
     streaming. Goal: prove the requirement->PR loop end-to-end.
   - Thicken in topological order: full streaming event types, real GitHub PR
     creation in `open_pr`, Redis pub/sub (multi-worker trigger), optional
     codebase index.

### Implementation Status (2026-07-28)

The vertical slice is **landed and verified**:

- All 25 tools registered (17 business + 6 read primitives +
  `drive_coding_agent` + `open_pr`). `open_pr` is the only
  `requires_approval=True` gate; `drive_coding_agent` is `mutating=True` with
  `requires_approval=False` (sandbox-isolated).
- Sandbox hardening **completed the local-path branch too** (originally a
  thicken item): both local-path and remote-URL repos clone into
  `workspace_root/run-<uuid>/` and run `git remote remove origin`. The slice
  therefore already covers thicken step 1.
- `AgentRuntime.run_events` (async generator) + `EventStreamService`
  broadcast + `GET /runs/{id}/stream` SSE endpoint + `AIAgent.jsx`
  `EventSource` subscription with live step rendering and terminal-status sync.
- E2E proof: real HTTP run against uvicorn shows `POST /run` → 201 → SSE
  events received by a streaming subscriber → `GET /runs/{id}` returns final
  state. Unit coverage in `tests/test_agent_slice_e2e.py` (4 tests) +
  contract tests in `test_ai_enhancements.py` / `test_ai_phase2.py`. Full
  suite: 904 passing.

**Still in thicken phase (NOT blocking the slice):**
- `open_pr` commits the branch in the sandbox clone but does not yet push to a
  real GitHub/GitLab remote or call their PR API. The HITL gate semantics are
  proven; provider PR creation is the next thicken step.
- No Redis pub/sub yet (single-worker EventStreamService is sufficient;
  ADR-0001 decision 6 defines the multi-worker upgrade trigger).

- Failed-run rerun entry: once [ADR-0002](0002-agent-run-resume-and-approval-closure.md)
  lands, an approved run that fails on resume (e.g. GitHub token expired)
  has no in-slice way to rerun. Thicken candidate: a "retry with the same
  workspace" UI affordance, dependent on the workspace not yet being swept.
- Retry policy for transient LLM/tool failures (provider rate-limits,
  network blips). Out of scope for ADR-0002's minimal `AgentError`; revisit
  once error codes are flowing through the UI.
- SSE resume sync: when a run pauses at `awaiting_approval` the background
  task returns and the SSE stream closes. If the user then approves the run
  (resume), the resulting `resumed`/`step`/`done` events are broadcast on
  the same channel but no client is subscribed — the AIAgent page shows
  `awaiting_approval` until a manual refresh. Thicken options: an in-page
  approve action that re-opens SSE, or a post-approval reconnect/repoll.

### Slice refinement (2026-07-28 grilling)

The vertical slice proved the happy path but left the approval -> resume
loop open. Five refinement decisions close it; see
[ADR-0002](0002-agent-run-resume-and-approval-closure.md) for the full
context, alternatives considered, and consequences. Summary: resume is a
suspended-step replay (no LLM re-invocation); workspace path is persisted
on `AgentRun`; a TTL sweeper reclaims disk; failures surface a structured
`error_code`; `decide_approval` is guarded by an optimistic lock.

## Consequences

- `code_agent/` loses its own UI ambitions; its frontend is the business
  agent's UI. The `CodingAgentRun` model persists as the internal execution
  record of `drive_coding_agent` invocations.
- In-process pub/sub means multi-worker deployment is a hard trigger to add
  Redis. Recorded in CONTEXT.md.
- Business agent cannot directly mutate files; this is deliberate and matches
  the planner-vs-executor split. Adding write primitives later would undo (a).
- The 28-item Jira list is NOT a backlog. P0 items like TOTP, i18n, plugins,
  multi-tenant, service desk are explicitly out of scope under B+C until they
  become real internal pain points.

## Explicit no-s (Jira parity items rejected under B+C)

17 items from `docs/jira-comparison-analysis.md` are explicitly rejected, not
deferred: TOTP / password policy / JQL / workflow visual editor / i18n /
dependency visualization / Portfolio / SLA / Service Desk portal / email
integration / plugin system / multi-tenant / SAML SSO / Grafana dashboards /
PWA / GDPR tooling / IDE plugin / data archival. The filter: anything that
exists for SaaS commercial reasons, or for which SOTA already gives a better
answer (JQL -> Agent natural language; dependency graph -> runtime exploration;
IDE plugin -> MCP Server).

5 items kept as roadmap supplements (defensive must-haves): API rate limiting,
realtime notifications, async task queue, Redis cache (multi-worker trigger),
Docker deployment.

5 items downgraded to pain-driven (not proactively built): hardcoded user bug,
search upgrade, mobile responsive, dark mode, kanban enhancements.

## Decision log from grilling session (2026-07-28)

Full session in CONTEXT.md "Decision Log" sections. 13 questions resolved,
5 branches closed (A-E). Two historical docs superseded.
