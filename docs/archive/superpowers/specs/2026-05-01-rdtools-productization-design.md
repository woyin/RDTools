# RDTools Productization Design

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

Date: 2026-05-01

## Summary

RDTools should become an internal-first product for teams that currently lack a usable R&D management system. The product direction is a unified R&D work item hub for multiple product lines or customers, multiple teams, and multiple projects.

The first version must make one behavior reliable: every demand, bug, change, idea, task, meeting conclusion, and code-related issue enters RDTools, gets clarified, receives ownership, moves through delivery, and leaves a test and release record.

The recommended product spine is:

`Product Line / Customer -> Team -> Project -> Unified Work Item Pool -> Plan -> Validate -> Release`

## Product Positioning

RDTools is not initially positioned as a broad JIRA + Confluence + GitLab clone. It should first become the internal operating system for R&D work intake and delivery.

The product should optimize for teams that have no consistent tool today:

- Work arrives from many channels and is easily lost.
- Requirements are vague or incomplete.
- Ownership and status are hard to see.
- Finished work is disconnected from tests, bugs, releases, and decisions.

The MVP should prove that RDTools can create one repeatable internal workflow before expanding into a commercial product.

## Primary Success Criteria

The main success criterion is: no work item is lost.

Supporting criteria:

- Work item quality improves through required structure and AI-assisted clarification.
- Execution becomes visible across product lines, teams, and projects.
- At least one complete delivery cycle can be run from intake to release.
- Test and release records can be traced back to the originating work items.

## Information Architecture

### Product Line / Customer

The product line or customer is the highest business boundary. It controls the primary context for business ownership, customer-specific delivery, permissions, views, and reporting.

Examples:

- A product line with multiple related projects.
- A customer account with custom delivery work.
- A business domain that needs separate reporting and access control.

### Team

The team is the organizational execution unit. It owns members, roles, default responsibility rules, and execution capacity. A team can serve multiple product lines or customers and can work across multiple projects.

### Project

The project is the delivery unit. It belongs to a product line or customer and can be associated with one or more teams. Projects contain releases, milestones, repositories, documents, and project-specific views of work items.

### Unified Work Item Pool

The work item pool is the daily operating surface. It receives all incoming work regardless of source or type. Items are then clarified, deduplicated, categorized, assigned, planned, validated, and released.

The product should avoid making "requirements" the only central concept. Requirement management remains important, but the broader product model should be a unified work item model.

## MVP Scope

### Must Have

- Product line or customer, team, and project ownership.
- A unified work item model for requirements, bugs, changes, tasks, ideas, and temporary requests.
- Multi-source intake through manual entry, pasted text, meeting notes, simple list import, and source metadata for code or external issue references.
- AI-assisted work item clarification: title, description, type, acceptance criteria, priority, risk, owner suggestion, and split suggestions.
- Basic workflow states: needs triage, needs review, ready for planning, in progress, needs validation, done, closed.
- Work item list, board, filters, and detail view.
- Assignment, priority, ownership, status, comments, source records, and parent-child relationships.
- Test cases and test results linked to work items.
- Release records linked to completed work items, bugs, risks, and release notes.
- Cross-context visibility by product line or customer, team, and project.

### Shallow First Version

- Wiki and knowledge base: project background, decisions, review notes, and release retrospectives.
- Git integration: repository registration and commit reference linkage, not a full code browser.
- Permissions: product line, team, and project role boundaries, not a complex rule matrix.
- Reporting: backlog, in progress, completed, blocked, validation failure, and release risk metrics.

### Out of Scope for MVP

- Full automation rule platform.
- Full approval-flow designer.
- Complex traceability matrix editor.
- Enterprise billing, tenant administration, and commercial packaging.
- Deep real-time integrations with chat, Git hosting, or customer support systems.

## Core Object Model

### Portfolio

Represents a product line or customer. This is the top-level business context for work, access, and reporting.

### Team

Represents a group of people that execute work. A team contains members and roles and can be linked to multiple portfolios, accounts, and projects.

### Project

Represents a delivery unit. A project belongs to one portfolio or account and can connect to teams, repositories, documents, releases, and milestones.

### WorkItem

Represents any unit of work that needs ownership and delivery.

Required fields:

- Title
- Description
- Type
- Source
- Status
- Priority
- Owner
- Product line or customer
- Team
- Project
- Acceptance criteria
- Risk
- Tags
- Parent item
- Child items
- Due date

Initial work item types:

- Requirement
- Bug
- Change
- Task
- Idea
- Decision follow-up
- Technical debt

### IntakeSource

Records how a work item entered RDTools. The first version stores source type, raw text, source URL or reference, creator, and import timestamp.

Initial source types:

- Manual
- Pasted text
- Meeting note
- Chat excerpt
- Git reference
- External issue
- Customer feedback

### TestCase and TestRun

Validate whether a work item satisfies its acceptance criteria. Test failures can create bugs that link back to the originating work item.

### Release

Groups completed work items, bugs, known risks, test status, release notes, and retrospective notes.

## Key User Flow

### 1. Capture

Users add incoming work from any source. The first version supports manual entry, pasted meeting notes, pasted chat records, simple list import, and source metadata for code or external issue references.

RDTools stores the raw source text so later clarification does not erase context.

### 2. Clarify

AI proposes a structured work item: type, title, description, acceptance criteria, priority, risks, possible owner, possible project, and split suggestions.

Humans confirm before an item becomes official. AI failure must degrade gracefully by keeping the raw item in a needs-triage state.

### 3. Route

A responsible user assigns product line or customer, team, project, owner, priority, and next status. The item can move to review, planning, execution, deferred, duplicate, or closed.

### 4. Execute

Teams work from lists and boards. Each work item exposes owner, status, blocker, comments, source, linked tests, linked bugs, and release readiness.

### 5. Validate

Users create or link test cases from work item acceptance criteria. Test runs record pass, fail, blocked, and skipped results. Failures can create bugs that remain traceable to the original work.

### 6. Release

A release collects completed work items and unresolved risks. RDTools generates release notes from selected items, test results, bug status, and manual notes.

### 7. Inspect

Leads can inspect backlog, in-progress work, blocked work, validation failures, release risk, and delivery throughput by product line or customer, team, and project.

## Navigation Model

The first version should not expose every module as a flat top-level page. Navigation should match the daily workflow.

### Workspace

The daily landing page. Shows needs-triage items, my work, team blockers, items awaiting validation, items awaiting release, and recent activity.

### Work Items

The product core. Supports intake, AI-assisted clarification, bulk triage, filters, lists, boards, and detail views.

Requirements and issues should become filtered views of work items.

### Planning

Contains iterations, milestones, and scheduling. It receives work items from the work item pool.

### Validation

Contains test cases, test runs, and bug feedback loops. It is organized around work item acceptance, not isolated test management.

### Releases

Contains release plans, release records, release notes, known risks, and release retrospectives.

### Knowledge

Contains wiki pages, decision records, review notes, and project context.

### Organization

Contains product lines or customers, teams, projects, members, roles, and permissions.

### Insights

Contains delivery and quality metrics across product lines, teams, and projects.

## Technical Design

The product should evolve from the existing FastAPI and React codebase without a large rewrite.

### Backend

Add new core models:

- `Portfolio`
- `Team`
- `Project` enhancements for product line or customer ownership
- `WorkItem`
- `IntakeSource`
- Work item links to tests, bugs, releases, and documents

Add unified work item APIs:

- List, filter, create, update, and delete work items
- Intake from manual and pasted sources
- AI clarification suggestions
- Status transitions
- Parent-child relationships
- Test and release linkage
- Cross-context reporting

Keep existing requirement APIs during migration. Requirements should initially become a filtered view or compatibility layer over `WorkItem(type=requirement)`.

The database should remain SQLite by default with PostgreSQL compatibility.

### Frontend

Add the new workflow-based navigation first, then build the core work item surfaces:

- Workspace
- Work item pool
- Intake and clarification flow
- Work item detail drawer or page
- Board and list views
- Planning, validation, release link panels

Existing pages should be grouped under the new navigation rather than deleted immediately.

Mock data should be reduced over time. Real API data should become the default path for the core workflow.

### AI

AI should be treated as an intake and clarification accelerator, not as the system of record.

Initial AI capabilities:

- Extract work items from raw text.
- Rewrite unclear items.
- Generate acceptance criteria.
- Suggest priority and risk.
- Suggest work item splits.
- Draft test cases from acceptance criteria.
- Draft release notes from completed items and test results.

All AI output must be reviewable before persistence.

## Migration Strategy

### Phase 1: Product Spine

Introduce product line or customer, team, project ownership, work items, intake sources, and workflow-based navigation.

### Phase 2: Work Item Hub

Build the core intake, clarification, triage, board, list, and detail experiences. Keep existing requirement and issue pages as views or compatibility entry points.

### Phase 3: Delivery Loop

Connect work items to planning, validation, bugs, and releases. Add the first complete end-to-end internal delivery acceptance flow.

### Phase 4: Productization

Improve reporting, permissions, import paths, onboarding, and data quality. Only after internal usage stabilizes should RDTools move toward external packaging.

## Error Handling and Degraded Behavior

- If AI clarification fails, preserve the raw intake item and mark it as needs triage.
- If a source import partially fails, import valid rows and report failed rows with reasons.
- If a linked project, team, or owner is missing, keep the item in an unassigned state with visible routing warnings.
- If test or release linkage fails, do not block work item updates; show the linkage error and allow retry.
- If permissions prevent access to a linked item, show that a restricted link exists without exposing protected details.

## Testing Strategy

Backend tests should cover:

- Work item creation and filtering.
- Status transitions.
- Product line or customer, team, and project scoping.
- AI clarification success and failure paths.
- Test case and release linkage.
- Permission boundaries.

Frontend tests should cover:

- Intake to triage flow.
- AI suggestion review and acceptance.
- Work item board movement.
- Detail view editing.
- Navigation grouping.

End-to-end acceptance should cover one complete internal workflow:

1. Paste a raw meeting note.
2. Extract and clarify work items.
3. Assign product line or customer, team, project, owner, and priority.
4. Move an item into execution.
5. Create or link test validation.
6. Add the completed item to a release.
7. Generate release notes and inspect traceability.

## Risks

The biggest product risk is breadth. RDTools already has many modules, but the first viable product needs one daily habit: all work enters the unified work item pool.

The biggest technical risk is concept duplication between requirements, issues, tasks, and work items. The migration must avoid creating parallel sources of truth.

The biggest adoption risk is data entry friction. Intake and AI clarification must make it easier to add work than to leave it in chat, documents, or memory.

## Approval Decisions

The following decisions are approved for the design:

- Internal-first productization before external commercialization.
- Product line or customer as the highest business boundary.
- Team as the execution organization.
- Project as the delivery unit.
- Unified work item pool as the product core.
- Work item model supersedes requirement-only modeling.
- Existing modules are migrated gradually instead of rewritten at once.
- AI is used to accelerate clarification and generation, while humans approve persisted output.
