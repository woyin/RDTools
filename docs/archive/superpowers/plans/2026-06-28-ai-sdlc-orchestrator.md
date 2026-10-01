# AI SDLC Orchestrator Implementation Plan

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a first version of an AI SDLC Orchestrator that turns a business goal into BA requirements, value linkage, implementation work items, and test cases.

**Architecture:** Add a focused backend domain `app/ai_sdlc` with deterministic fallback planning so the feature works even without live LLM credentials. The apply endpoint persists a BA requirement tree, linked work items with value-map tags, and AI-generated test cases; the frontend adds an `/ai-sdlc` page to preview and apply the plan.

**Tech Stack:** FastAPI, SQLAlchemy async, Pydantic, React/Vite/Tailwind, Pytest/httpx.

---

### Task 1: Backend Orchestrator API

**Files:**
- Create: `backend/app/ai_sdlc/__init__.py`
- Create: `backend/app/ai_sdlc/schemas.py`
- Create: `backend/app/ai_sdlc/service.py`
- Create: `backend/app/ai_sdlc/router.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_ai_sdlc_orchestrator.py`

- [ ] Write failing tests for preview and apply.
- [ ] Implement schemas for preview/apply requests and response artifacts.
- [ ] Implement deterministic plan builder from raw business goal.
- [ ] Implement apply service to create requirement tree, work items, and test cases.
- [ ] Register router and run tests.

### Task 2: Frontend Orchestrator Page

**Files:**
- Modify: `frontend/src/api/client.js`
- Modify: `frontend/src/App.jsx`
- Modify: `frontend/src/layouts/MainLayout.jsx`
- Modify: `frontend/src/components/CommandPalette.jsx`
- Create: `frontend/src/pages/AISDLC.jsx`

- [ ] Add `aiSdlcApi.preview/apply` client methods.
- [ ] Add `/ai-sdlc` route, sidebar item, command palette shortcut.
- [ ] Build page with project selector, raw business goal input, preview cards, and apply action.
- [ ] Link created artifacts to requirements, tests, and value map.

### Task 3: Verification

**Commands:**
- `cd backend && .venv/bin/pytest tests/test_ai_sdlc_orchestrator.py tests/test_business_analysis_requirements.py tests/test_value_maps_api.py -q`
- `cd frontend && npx eslint src/pages/AISDLC.jsx src/pages/Requirements.jsx src/pages/ValueMap.jsx src/App.jsx src/layouts/MainLayout.jsx src/components/CommandPalette.jsx`
- `cd frontend && npm run build`
