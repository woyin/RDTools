# ADR-0014: Replace the team's daily Jira usage with a unified Work Item core and embedded AI

Status: accepted (2026-09-28); core scope and Jira-import decisions are supplemented/superseded by [ADR-0015](0015-basic-project-management-and-no-jira-import.md) (2026-09-30). The text below preserves the original decision; the current plan requires time tracking, personnel planning, dependencies, traditional timelines and custom workflows, and excludes Jira data import. Supersedes the positioning statements of
[ADR-0001](0001-agent-native-roadmap.md) ("not a Jira commercial competitor",
Jira list as reference-only) and [ADR-0013](0013-dogfood-main-chain-testing-first-embedded-ai-draft.md)
("the Jira-parity interpretation is closed") **only where they conflict with
this ADR**. Their AI Draft principle, internal-first scope and dogfood
acceptance style remain in force.

## Context

The team currently runs its R&D process on Jira. The product owner decided
(2026-09-28) that RDTools must become the tool that replaces that daily Jira
usage, with AI built in.

A gap review on 2026-09-28 (see
[plan](../plans/2026-09-28-jira-replacement/00-gap-analysis.md)) found:

- AI breadth exists (30+ `/ai/*` endpoints, AI Draft, usage ledger), but in
  local development the backend does not load the repository `.env` model
  settings and silently falls back to a default model; the configured gateway
  offers no embedding model, so semantic features silently degrade.
- Four overlapping work-unit models exist: `WorkItem`, `Issue` (has
  `issue_key`, `story_points`), `Requirement` and `SprintItem` (own title,
  status and points). Jira users expect exactly one Issue.
- Jira's daily core is missing or shallow: no human-readable key or permalink
  detail page, no drag-and-drop board or ranked backlog, no query language,
  no Markdown editor or @mention, no email notification, no live board refresh.
- Recent work concentrated on the autonomous coding-delivery line (27 of 56
  tasks in the 2026-09-26 plan still open), which does not move the team off
  Jira.

## Decision

1. **Positioning.** RDTools is an internal-first replacement for the team's
   *daily* Jira usage plus embedded AI. The core set is: project-keyed Work
   Items with permalink detail pages, issue hierarchy (epic → story/task/bug →
   subtask), board with drag-and-drop, ranked backlog and sprint planning,
   query language with saved filters and bulk edit, Markdown with @mention,
   watchers, in-app/email/live notifications, sprint reports, Git linkage by
   key, and finally Jira import.
   **Explicitly out of scope:** Service Desk/customer portal, plugin
   marketplace, multi-tenancy, field-configuration/screen-scheme parity,
   Confluence parity.
2. **One Issue.** `WorkItem` is the only issue entity. `Issue` and
   `Requirement` data migrate into `WorkItem` (old keys kept as aliases) and
   their modules are retired. `SprintItem` becomes sprint membership plus
   executor/reviewer; title, description, points and board status come from the
   Work Item.
3. **Jira-shaped identity and planning fields.** Project Work Items get a
   stable `PROJECTKEY-N` key allocated atomically per project; a rank field
   orders backlog and board; types add `epic`, `story`, `subtask`; Work Items
   gain story points, labels and resolution.
4. **Statuses are read through categories.** Every status belongs to
   `todo | in_progress | done`. Code that needs lifecycle semantics uses the
   category, not status names. Per-project custom statuses are delivered only
   after a separate design note is accepted (task JR-W02).
5. **AI is embedded in the Jira flows** (create, triage, detail, search,
   backlog, sprint, reports). Every AI output remains an AI Draft that a person
   adopts. Missing or broken AI configuration must be visible to users and
   operators; it must never silently fall back to another model or to empty
   output.
6. **The autonomous delivery line is frozen.** Existing code and verified
   tasks of the 2026-09-26 plan stay; its open tasks are not scheduled unless a
   task of this plan explicitly depends on them.
7. **Jira import comes last.** The team first runs one fresh sprint in
   RDTools; import and cut-over follow once the core is accepted.
8. **Implementation and acceptance are separated.** Implementing agents move
   tasks to `ready_for_acceptance`; only the acceptor marks them `accepted`
   after re-running the gates and exercising the feature.

## Considered options

- *Full Jira feature parity*: unbounded, and most of it is unused by a 5–10
  person team. Rejected.
- *Adopt an existing open-source tracker (e.g. Plane) and add AI*: cheaper to
  use, but loses the AI Draft governance, usage ledger and the team's control of
  the process. Rejected by the product owner.
- *Continue the autonomous delivery line first*: strongest differentiator on
  paper, but does not remove any daily Jira dependency. Deferred.

## Consequences

- `CONTEXT.md` positioning and terms (Work Item Key, Rank, Board, Backlog,
  Status Category, Sprint Item) change with the implementing tasks.
- Non-core modules are hidden from primary navigation behind feature flags;
  their code is not deleted by this ADR.
- The `/issues` and `/requirements` APIs are removed after one release of
  compatibility behaviour; clients use `/work-items`.
