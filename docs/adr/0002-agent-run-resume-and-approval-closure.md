# ADR-0002: Agent run resume and approval closure

Status: accepted (2026-07-28)

Cross-references: [ADR-0001](0001-agent-native-roadmap.md) decision 3
(approval = per PR) and decision 8 (vertical slice then thicken). This ADR
codifies the five hard-to-reverse refinement decisions surfaced in the
2026-07-28 grilling session that close the slice's approval-resume loop.

## Context

The vertical slice landed (see ADR-0001 "Implementation Status") proves the
happy path: `POST /run` -> agent acts -> `open_pr` raises
`ApprovalRequired` -> `ApprovalRequest` is created -> user decides. Code
inspection on 2026-07-28 found five gaps that each independently break the
"approval was granted -> a PR actually opens" promise:

1. **Resume gap.** `_drive_existing_run`
   (`backend/app/ai/agents/service.py:240-340`) catches `ApprovalRequired`,
   writes an `ApprovalRequest` with `entity_type="custom"` but leaves
   `entity_id` null, then the background task returns.
   `approvals/service.py:decide_approval` only mutates approval status and
   triggers automations -- it never resumes the run. The run stays
   `awaiting_approval` forever; `open_pr` never re-executes after approval.
2. **Workspace loss on resume.** `_resolve_project_workspace`
   (`backend/app/ai/agents/code_tools.py:31-67`) caches the clone path in an
   in-memory `AIService._code_workspace_cache`. On a new request (the resume
   path) the cache is empty -> a fresh clone is made -> the coding agent's
   in-sandbox edits are gone -> `open_pr` opens an empty PR.
3. **Unbounded disk.** No `shutil.rmtree` / cleanup exists anywhere. Every
   run leaves `workspace_root/run-<uuid>/` on disk forever.
4. **Opaque errors.** Every failure collapses to `status=failed` +
   `str(exc)`. No error code, no structured message, no way for the UI to
   tell "GitHub token expired" from "sandbox clone failed".
5. **Concurrent decide.** `decide_approval` has no lock. Two near-simultaneous
   calls (double-click, automations + manual) both see `pending`, both flip
   to `approved`, both enter resume -> two PRs opened and a broken run state
   machine. `trigger_automations` has the same double-fire risk.

## Decisions

### Decision 1: Resume shape = suspended-step (no LLM replay)

On approval, execute ONLY the paused tool step (`open_pr`) directly via
`call_tool`, append a new `AgentRunStep`, then set the run `completed`. The
runtime is NOT re-invoked and the LLM is NOT re-prompted.

- **Alternatives rejected.** (alpha) Full runtime replay: re-enter the
  ReAct loop and let the LLM re-derive the `open_pr` call. Rejected because
  ADR-0001 decision 3 says approval granularity = per PR; the user has
  authorized a specific PR, not a fresh planning pass. Replay also
  multiplies cost and non-determinism for zero user value in the slice.
- **Consequences.** Resume is ~40 lines in the approval-decide path. The
  paused step's arguments must be recoverable from the run record (captured
  when `ApprovalRequired` is caught). No runtime signature changes.

### Decision 2: Workspace path persisted on `AgentRun`

Add a nullable `workspace_path Text` column to `AgentRun`. Set it in
`_drive_existing_run` when catching `ApprovalRequired`. Set
`ApprovalRequest.entity_id = run.id` so the approval-decide path can find
the run. Resume reads `AgentRun.workspace_path` directly, bypassing the
in-memory cache entirely.

- **Alternatives rejected.** (II) Parse the path out of the approval
  description text -- fragile, couples display text to control data.
  (III) A `metadata_json` blob on `ApprovalRequest` -- YAGNI; there is
  exactly one gated tool today and `entity_id` already gives us the run.
- **Consequences.** One schema column. The in-memory cache stays for the
  single-request happy path but is no longer load-bearing for resume.

### Decision 3: Disk cleanup = TTL sweeper

A TTL-based sweeper job in `app/scheduler/`. Pending approvals get a 24h
approval window; runs that reach a terminal state get a 1h observation
window. After the TTL fires the sweeper auto-rejects any still-pending
approval, sets the run `failed`, and `shutil.rmtree`s the workspace. Both
TTLs are configurable in `config.yaml`.

- **Alternatives rejected.** (P) Immediate cleanup on run completion --
  conflicts with decisions 1 and 2: resume needs the workspace preserved
  across the approval window. (R) No cleanup -- violates sandbox isolation
  spirit and is an unbounded disk bomb.
- **Consequences.** The existing scheduler is a hand-rolled `asyncio.sleep`
  loop in `app/main.py`, not APScheduler. The sweeper is added as a new job
  module under `app/scheduler/` and called from the loop. Because the 1h
  TTL is finer than the existing 24h cadence, the sweeper runs on its own
  shorter interval rather than being wedged into the daily tick.

### Decision 4: Error classification = minimal `AgentError` + `error_code`

Introduce `AgentError(Exception)` carrying a `code`
(`provider_auth / tool_timeout / sandbox_clone_failed / llm_unavailable /
unknown`) and a Chinese-readable `user_message`. Add a nullable
`error_code` column to `AgentRun`. One boundary throws `AgentError`
explicitly today: `_resolve_project_workspace` clone failure
(`sandbox_clone_failed`). The `tool_timeout` code is defined for future
use but has no throwing site in the slice -- coding-agent timeouts are
captured inside `_execute` and surface as a completed run with
`status=timed_out`, never as a raised exception, so a `call_tool`-level
`wait_for` wrapper is deferred to thicken. All other exceptions (LLM
provider auth/rate-limit/network) are classified by a `classify(exc)`
fallback in the service-layer except block into `provider_auth /
llm_unavailable / unknown`. No retry in the slice.

- **Alternatives rejected.** (alpha) Classify only in the service layer via
  `isinstance` against SDK exception types -- fragile across provider
  upgrades and leaves the two most user-actionable failures
  (clone / timeout) without dedicated codes. (gamma) Full typed errors at
  every layer -- violates ADR-0001 decision 8's "no new cross-cutting
  abstraction in the slice".
- **Consequences.** ~30 lines. Two call sites raise typed errors; the
  service except block reuses the same classify logic for the resume
  failure path (see decision 5).

### Decision 5: Resume failure = run `failed`, approval stays `approved`

If the resumed `call_tool(open_pr)` throws, the run is set `failed` with
`error_code` + `user_message` from decision 4's `AgentError`. The approval
record stays `approved` -- approval is the user's authorization (an
irreversible intent event); the run is the execution result (which can
fail). The two are deliberately decoupled.

- **Alternatives rejected.** (beta) Roll the approval back to `pending` on
  resume failure so the user can re-approve to retry -- couples two
  concepts that should stay independent, confuses the audit trail, and
  fights the optimistic lock (see below) which guards
  `pending -> approved` as one-way. (gamma) A `retry_pending` intermediate
  state with a counter -- new state + retry scheduler in the slice,
  rejected by ADR-0001 decision 8.
- **Consequences.** A user who approves but gets a failed run has no
  in-slice way to rerun. "Failed-run rerun entry" is recorded as a thicken
  candidate in ADR-0001; it likely takes the form of a "retry with the same
  workspace" UI affordance and depends on the workspace not yet having
  been swept by decision 3's TTL.

## Concurrent decide protection (context, not a standalone ADR decision)

`decide_approval` flips the approval status with
`UPDATE ... SET status='approved' WHERE id=:id AND status='pending'
RETURNING *`. Only the request that receives a row proceeds into resume
and `trigger_automations`; the loser gets an empty result and returns
"already processed". This is a textbook optimistic-lock pattern, reversible
and unsurprising, so it is recorded here for context rather than as a
sixth ADR-level decision. It also incidentally deduplicates automation
firing.

## Consequences summary

- Five schema additions land in one migration: `AgentRun.workspace_path`,
  `AgentRun.error_code`, and the `ApprovalRequest.entity_id` write path
  (column already exists, was unused for agent runs).
- The resume loop is closed end-to-end: approval -> run resumes -> PR opens
  (or run fails with a readable code).
- Slice stays thin: no new infrastructure (no Redis, no APScheduler, no
  retry scheduler), no new runtime signature, no new agent state beyond
  `failed` with structured error.
- Thicken candidates carried forward: real GitHub/GitLab PR creation in
  `open_pr` (already in ADR-0001), failed-run rerun entry, retry policy for
  transient LLM/tool failures.
