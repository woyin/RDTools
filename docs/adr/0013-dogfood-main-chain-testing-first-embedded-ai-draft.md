# ADR-0013: Dogfood-driven main-chain completion — testing first, embedded AI Draft assistance before Agent autonomy

Status: accepted (2026-08-12); the closed "Jira-parity interpretation" is partially superseded by [ADR-0014](0014-jira-replacement-core-with-embedded-ai.md) (2026-09-28)

## Context

The request "build RDTools into a small-team platform similar to JIRA/ZenTao"
conflicted with ADR-0001's positioning ("not a Jira/Confluence/GitLab clone").
A grilling session (2026-08-12) resolved it: "similar to JIRA/ZenTao" is
shorthand for *basic R&D lifecycle features being complete and usable*, not
feature parity. ADR-0001's positioning, explicit no-s, and Agent roadmap stand.

Code inspection showed the main delivery chain (project → requirement → sprint
→ work item → testing → release) is uneven: `work_items` is deep (four service
layers, benchmarks, optimistic locking), while `testing` + `test_runs` are
router+schemas only, with no service layer — the thinnest mandatory link.

The acceptance criterion is dogfood: a real small team (5–10 people, currently
on spreadsheets + chat) runs one full real iteration in RDTools without falling
back. Historical data starts from zero; import is on-demand only.

## Decision

1. **Main-chain-first, dogfood-verified.** Completeness is measured by real
   usage of the chain, not module coverage.
2. **Testing is hardened first** (test case → run → defect back-link, gaining
   a service layer), then `sprints`/`requirements`.
3. **Embedded AI assistance before Agent autonomy** for this round. AI sinks
   into chain nodes in this order: test-case generation → Intake parsing →
   scheduling entry point → defect root-cause. The ADR-0001 Agent line
   continues at its own pace but does not take resources from this round.
4. **All AI output is an AI Draft**: candidate output awaiting human review and
   adoption; it never writes formal domain records directly (term recorded in
   CONTEXT.md; AI Schedule Suggestion is one instance).

### Definition of done for this round

1. Testing link usable: case → run → defect back-link, with service layers.
2. First embedded AI shipped: test-case generation drafts under the AI Draft
   principle.
3. A real team completes one full iteration in RDTools.

## Considered options (rejected)

- Polish all ~70 modules to equal depth (Jira-parity style): no feedback loop,
  contradicts internal-first positioning.
- Agent autonomy line as the main push: strongest differentiator but furthest
  from daily dogfood value; already progressing under ADR-0001.
- Full historical data migration before dogfood: migration becomes its own
  long project and delays real usage.

## Consequences

- `testing`/`test_runs` gain service-layer depth modeled on `work_items`;
  defects raised from test runs link back as defect Work Items.
- New embedded AI surfaces must adopt the AI Draft pattern; direct-write AI is
  prohibited for formal records.
- The Jira-parity interpretation of "similar to JIRA/ZenTao" is closed;
  future similar requests should be read against this ADR first.
