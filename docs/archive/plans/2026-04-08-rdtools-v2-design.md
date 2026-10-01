# RDTools V2 — 轻量级研发管理平台 Implementation Plan

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../plans/2026-09-28-jira-replacement/README.md)。

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Evolve RDTools into a lightweight JIRA + Confluence + GitLab alternative for small teams (≤20 people), with SQLite as default database while keeping PostgreSQL compatibility.

**Architecture:** Multi-module FastAPI backend with SQLAlchemy dialect-agnostic ORM. React 19 frontend with Tailwind CSS. New modules: Wiki (knowledge base), Comments/Activity (collaboration), Team Management, Git Integration. Database layer uses a custom UUID type that works across SQLite and PostgreSQL.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy 2.0 (async), aiosqlite + asyncpg, Alembic, React 19, Vite 8, Tailwind CSS 4, Lucide React, Axios.

---

## Phase 1: Database Migration — SQLite Default + PostgreSQL Compatible

### Task 1: Portable UUID and Enum Types

**Files:**
- Create: `backend/app/core/types.py`
- Modify: `backend/app/models/base.py`
- Modify: `backend/pyproject.toml` (add aiosqlite)

Create a custom SQLAlchemy `GUID` type that stores as CHAR(32) in SQLite and native UUID in PostgreSQL. Replace all `sqlalchemy.dialects.postgresql.UUID` usages. Use `String` for enums instead of PostgreSQL-specific `Enum` to avoid dialect issues with SQLite.

### Task 2: Update Database Configuration

**Files:**
- Modify: `backend/app/core/config.py`
- Modify: `backend/app/core/database.py`
- Modify: `backend/config.yaml`
- Modify: `backend/alembic.ini`
- Modify: `backend/alembic/env.py`

Default database URL to `sqlite+aiosqlite:///./rdtools.db`. Engine creation must handle SQLite (no pool_size, `connect_args={"check_same_thread": False}`). Alembic must support both dialects with `render_as_batch=True` for SQLite ALTER TABLE support.

### Task 3: Update All Models to Use Portable Types

**Files:**
- Modify: `backend/app/models/user.py`
- Modify: `backend/app/models/project.py`
- Modify: `backend/app/models/requirement.py`
- Modify: `backend/app/models/sprint.py`
- Modify: `backend/app/models/test_case.py`

Replace all `UUID(as_uuid=True)` with `GUID()`. Replace `Enum(EnumType)` with `String(50)` using the enum's `.value`. Keep Python-side enum validation in Pydantic schemas.

### Task 4: Create Initial Migration and Test

Generate Alembic migration, test with SQLite database creation.

---

## Phase 2: Knowledge Base (Confluence-like Wiki)

### Task 5: Wiki Data Models

**Files:**
- Create: `backend/app/models/wiki.py`
- Modify: `backend/app/models/__init__.py`

Models:
- `WikiSpace`: id, project_id (FK), name, description, icon
- `WikiPage`: id, space_id (FK), parent_id (self FK), title, content (Markdown), author_id, sort_order
- `WikiPageVersion`: id, page_id (FK), content, version_number, edited_by, edit_summary
- `WikiComment`: id, page_id (FK), author_id, content, parent_id (self FK for threads)

### Task 6: Wiki Backend API

**Files:**
- Create: `backend/app/wiki/__init__.py`
- Create: `backend/app/wiki/schemas.py`
- Create: `backend/app/wiki/router.py`
- Modify: `backend/app/main.py`

Endpoints:
- `GET/POST /wiki/spaces` — List/create spaces
- `GET/PUT/DELETE /wiki/spaces/{id}` — Space CRUD
- `GET/POST /wiki/pages` — List/create pages (filter by space_id)
- `GET/PUT/DELETE /wiki/pages/{id}` — Page CRUD
- `GET /wiki/pages/{id}/versions` — Version history
- `POST /wiki/pages/{id}/comments` — Add comment
- `GET /wiki/search?q=` — Full-text search across pages

### Task 7: Wiki Frontend Pages

**Files:**
- Create: `frontend/src/pages/Wiki.jsx`
- Modify: `frontend/src/App.jsx`
- Modify: `frontend/src/layouts/MainLayout.jsx`
- Modify: `frontend/src/api/client.js`

Components:
- Page tree sidebar (collapsible, drag-sortable later)
- Markdown editor with preview (split view)
- Page detail view with rendered Markdown
- Version history panel
- Comments section
- Search functionality

---

## Phase 3: Comments & Activity System

### Task 8: Generic Comments Model

**Files:**
- Create: `backend/app/models/comment.py`
- Modify: `backend/app/models/__init__.py`

Polymorphic comment model:
- `Comment`: id, entity_type (requirement/sprint_item/wiki_page), entity_id, author_id, content, parent_id (threading), created_at

### Task 9: Activity Log

**Files:**
- Create: `backend/app/models/activity.py`
- Create: `backend/app/activity/__init__.py`
- Create: `backend/app/activity/service.py`
- Create: `backend/app/activity/router.py`
- Modify: `backend/app/models/__init__.py`
- Modify: `backend/app/main.py`

Model:
- `ActivityLog`: id, project_id, user_id, action (created/updated/deleted/commented/status_changed), entity_type, entity_id, details (JSON), created_at

Endpoints:
- `GET /activities?project_id=&limit=` — Recent activities
- Auto-log on CRUD operations via middleware or service helper

### Task 10: Comments API + Frontend Integration

**Files:**
- Create: `backend/app/comments/__init__.py`
- Create: `backend/app/comments/schemas.py`
- Create: `backend/app/comments/router.py`
- Modify: `backend/app/main.py`

Add comment sections to Requirements detail panel and Sprint item detail.

---

## Phase 4: Team Management

### Task 11: Team & Member Models

**Files:**
- Create: `backend/app/models/team.py`
- Modify: `backend/app/models/__init__.py`

Models:
- `ProjectMember`: project_id, user_id, role (owner/admin/member/viewer)
- Simple membership model — no separate team entity for ≤20 people

### Task 12: Team Management API + Frontend

**Files:**
- Create: `backend/app/teams/__init__.py`
- Create: `backend/app/teams/schemas.py`
- Create: `backend/app/teams/router.py`
- Create: `frontend/src/pages/TeamManagement.jsx`
- Modify: `frontend/src/App.jsx`
- Modify: `frontend/src/layouts/MainLayout.jsx`
- Modify: `backend/app/main.py`

Endpoints:
- `GET /projects/{id}/members` — List members
- `POST /projects/{id}/members` — Add member
- `PUT /projects/{id}/members/{user_id}` — Update role
- `DELETE /projects/{id}/members/{user_id}` — Remove member
- `GET /users` — List all users (for member picker)

---

## Phase 5: Lightweight Git Integration

### Task 13: Git Repository Model & API

**Files:**
- Create: `backend/app/models/repository.py`
- Create: `backend/app/git/__init__.py`
- Create: `backend/app/git/schemas.py`
- Create: `backend/app/git/service.py`
- Create: `backend/app/git/router.py`
- Modify: `backend/app/models/__init__.py`
- Modify: `backend/app/main.py`

Models:
- `Repository`: id, project_id, name, url, description, default_branch

Service (using `git` CLI or `gitpython`):
- Clone/pull repos to server-side cache
- Browse files at a given ref
- List commits with optional path filter
- Link commits to requirements by parsing commit messages

Endpoints:
- `GET/POST /repos` — List/add repositories
- `GET /repos/{id}/tree?ref=&path=` — File tree
- `GET /repos/{id}/blob?ref=&path=` — File content
- `GET /repos/{id}/commits?ref=&path=` — Commit log
- `GET /repos/{id}/commit/{sha}` — Single commit detail

### Task 14: Git Frontend Pages

**Files:**
- Create: `frontend/src/pages/Repositories.jsx`
- Modify: `frontend/src/App.jsx`
- Modify: `frontend/src/layouts/MainLayout.jsx`
- Modify: `frontend/src/api/client.js`

Components:
- Repository list with add form
- File tree browser (collapsible directories)
- File viewer with syntax highlighting
- Commit log with diff view
- Link display: commit → related requirement

---

## Phase 6: Dashboard Enhancement

### Task 15: Enhanced Dashboard

**Files:**
- Modify: `frontend/src/pages/Dashboard.jsx`
- Modify: `frontend/src/api/client.js`

Add:
- Activity timeline (from activity log)
- My tasks / assigned items widget
- Sprint burndown (simple chart)
- Quick actions (create requirement, start sprint, write doc)
- Team overview widget

---

## Execution Order

1 → 2 → 3 → 4 (Database foundation — must be first)
5 → 6 → 7 (Wiki — highest-value new feature)
8 → 9 → 10 (Comments/Activity — enhances collaboration)
11 → 12 (Team management)
13 → 14 (Git integration)
15 (Dashboard polish)
