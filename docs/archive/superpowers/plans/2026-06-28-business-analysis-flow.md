# Business Analysis Flow Implementation Plan

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Business Analysis demand types, BA value fields, and value-map coupling into RDTools' existing requirements workflow.

**Architecture:** Extend the existing `Requirement` aggregate with BA metadata and keep `WorkItem` as the value-map projection source. Requirement create/update synchronizes BA metadata into linked `WorkItem.tags`, while the value-map API enriches work-item nodes with linked requirement type coverage.

**Tech Stack:** FastAPI, SQLAlchemy async models, Alembic, Pytest/httpx, React/Vite/Tailwind.

---

### Task 1: Backend BA requirement fields and sync

**Files:**
- Modify: `backend/app/models/requirement.py`
- Modify: `backend/app/requirements/schemas.py`
- Modify: `backend/app/requirements/router.py`
- Create: `backend/alembic/versions/20260628_0010_business_analysis_fields.py`
- Test: `backend/tests/test_business_analysis_requirements.py`

- [ ] Write tests proving BA fields are accepted and synced into linked work item tags.
- [ ] Run the tests and verify they fail before implementation.
- [ ] Add enum values `solution_functional`, `solution_non_functional`, `transition` and BA columns.
- [ ] Add request/response schema fields.
- [ ] Sync tags on requirement create/update.
- [ ] Add migration.
- [ ] Run tests and verify green.

### Task 2: Value map BA enrichment

**Files:**
- Modify: `backend/app/value_maps/schemas.py`
- Modify: `backend/app/value_maps/service.py`
- Modify: `backend/app/value_maps/router.py`
- Test: `backend/tests/test_business_analysis_requirements.py`

- [ ] Write tests proving value-map nodes expose linked `requirement_type` and outcome coverage.
- [ ] Run tests and verify failure.
- [ ] Query requirements by project in value-map router.
- [ ] Enrich work-item nodes and outcome aggregates with BA type coverage.
- [ ] Run tests and verify green.

### Task 3: Frontend BA workflow

**Files:**
- Modify: `frontend/src/pages/Requirements.jsx`
- Modify: `frontend/src/pages/ValueMap.jsx`

- [ ] Extend BA type labels, filters, mock data, create form fields, detail rendering.
- [ ] Add value-map deep link from requirement detail when `value_outcome` exists.
- [ ] Display requirement type/BA coverage in value-map cards.
- [ ] Run targeted ESLint and Vite build.

### Task 4: Verification

**Commands:**
- `cd backend && .venv/bin/pytest tests/test_business_analysis_requirements.py tests/test_value_maps_api.py -q`
- `cd frontend && npx eslint src/pages/Requirements.jsx src/pages/ValueMap.jsx src/App.jsx src/layouts/MainLayout.jsx src/components/CommandPalette.jsx`
- `cd frontend && npm run build`

**Self-review:** Covers BA demand types, full-flow BA metadata, requirement-value coupling, value-map enrichment, and UI entry points. No placeholders remain.
