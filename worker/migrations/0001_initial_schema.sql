-- RDTools D1 Schema - Ported from SQLAlchemy models
-- Using deferred foreign keys to handle circular dependencies

PRAGMA foreign_keys = OFF;

-- Core entities (no dependencies)
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  email TEXT NOT NULL UNIQUE,
  hashed_password TEXT,
  full_name TEXT,
  is_active INTEGER DEFAULT 1,
  role TEXT DEFAULT 'developer',
  external_id TEXT UNIQUE,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);
CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);

CREATE TABLE IF NOT EXISTS portfolios (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  key TEXT NOT NULL UNIQUE,
  description TEXT,
  status TEXT DEFAULT 'active',
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_portfolios_key ON portfolios(key);

-- Projects (depends on users, portfolios)
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  key TEXT NOT NULL UNIQUE,
  description TEXT,
  status TEXT DEFAULT 'active',
  owner_id TEXT NOT NULL REFERENCES users(id),
  portfolio_id TEXT REFERENCES portfolios(id),
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_projects_key ON projects(key);
CREATE INDEX IF NOT EXISTS idx_projects_owner_id ON projects(owner_id);
CREATE INDEX IF NOT EXISTS idx_projects_portfolio_id ON projects(portfolio_id);

-- Teams (depends on portfolios)
CREATE TABLE IF NOT EXISTS teams (
  id TEXT PRIMARY KEY,
  portfolio_id TEXT REFERENCES portfolios(id),
  name TEXT NOT NULL,
  key TEXT NOT NULL UNIQUE,
  description TEXT,
  status TEXT DEFAULT 'active',
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_teams_key ON teams(key);
CREATE INDEX IF NOT EXISTS idx_teams_portfolio_id ON teams(portfolio_id);

-- Team membership (depends on teams, users)
CREATE TABLE IF NOT EXISTS team_members (
  id TEXT PRIMARY KEY,
  team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role TEXT DEFAULT 'member',
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_team_members_team_id ON team_members(team_id);
CREATE INDEX IF NOT EXISTS idx_team_members_user_id ON team_members(user_id);

-- Project-team associations (depends on projects, teams)
CREATE TABLE IF NOT EXISTS project_teams (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  team_id TEXT NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
  role TEXT DEFAULT 'member',
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_project_teams_project_id ON project_teams(project_id);
CREATE INDEX IF NOT EXISTS idx_project_teams_team_id ON project_teams(team_id);

-- Project membership (depends on projects, users)
CREATE TABLE IF NOT EXISTS project_members (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role TEXT DEFAULT 'member',
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_project_members_project_id ON project_members(project_id);
CREATE INDEX IF NOT EXISTS idx_project_members_user_id ON project_members(user_id);

-- Work items (depends on projects, users, teams, portfolios)
CREATE TABLE IF NOT EXISTS work_items (
  id TEXT PRIMARY KEY,
  portfolio_id TEXT REFERENCES portfolios(id),
  team_id TEXT REFERENCES teams(id),
  project_id TEXT REFERENCES projects(id),
  parent_id TEXT REFERENCES work_items(id),
  title TEXT NOT NULL,
  description TEXT,
  type TEXT DEFAULT 'requirement',
  status TEXT DEFAULT 'needs_triage',
  priority TEXT DEFAULT 'medium',
  owner_id TEXT REFERENCES users(id),
  reporter_id TEXT REFERENCES users(id),
  acceptance_criteria TEXT,
  risk TEXT,
  tags TEXT,
  due_date INTEGER,
  start_date INTEGER,
  original_estimate REAL,
  remaining_estimate REAL,
  completion_percentage REAL DEFAULT 0.0,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_work_items_portfolio_id ON work_items(portfolio_id);
CREATE INDEX IF NOT EXISTS idx_work_items_team_id ON work_items(team_id);
CREATE INDEX IF NOT EXISTS idx_work_items_project_id ON work_items(project_id);
CREATE INDEX IF NOT EXISTS idx_work_items_parent_id ON work_items(parent_id);
CREATE INDEX IF NOT EXISTS idx_work_items_type ON work_items(type);
CREATE INDEX IF NOT EXISTS idx_work_items_status ON work_items(status);
CREATE INDEX IF NOT EXISTS idx_work_items_priority ON work_items(priority);
CREATE INDEX IF NOT EXISTS idx_work_items_owner_id ON work_items(owner_id);

-- Work item links (depends on work_items)
CREATE TABLE IF NOT EXISTS work_item_links (
  id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES work_items(id) ON DELETE CASCADE,
  target_id TEXT NOT NULL REFERENCES work_items(id) ON DELETE CASCADE,
  link_type TEXT DEFAULT 'relates_to',
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_work_item_links_source_id ON work_item_links(source_id);
CREATE INDEX IF NOT EXISTS idx_work_item_links_target_id ON work_item_links(target_id);

-- Requirements (depends on projects, users, work_items)
CREATE TABLE IF NOT EXISTS requirements (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id),
  parent_id TEXT REFERENCES requirements(id),
  work_item_id TEXT REFERENCES work_items(id),
  title TEXT NOT NULL,
  description TEXT,
  type TEXT DEFAULT 'functional',
  priority TEXT DEFAULT 'medium',
  status TEXT DEFAULT 'draft',
  assignee_id TEXT REFERENCES users(id),
  reporter_id TEXT NOT NULL REFERENCES users(id),
  acceptance_criteria TEXT,
  notes TEXT,
  sort_order INTEGER DEFAULT 0,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_requirements_project_id ON requirements(project_id);
CREATE INDEX IF NOT EXISTS idx_requirements_parent_id ON requirements(parent_id);
CREATE INDEX IF NOT EXISTS idx_requirements_work_item_id ON requirements(work_item_id);
CREATE INDEX IF NOT EXISTS idx_requirements_assignee_id ON requirements(assignee_id);

-- Sprints (depends on projects)
CREATE TABLE IF NOT EXISTS sprints (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id),
  name TEXT NOT NULL,
  goal TEXT,
  status TEXT DEFAULT 'planning',
  start_date INTEGER,
  end_date INTEGER,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_sprints_project_id ON sprints(project_id);

-- Sprint items (depends on sprints, requirements, work_items, users)
CREATE TABLE IF NOT EXISTS sprint_items (
  id TEXT PRIMARY KEY,
  sprint_id TEXT NOT NULL REFERENCES sprints(id) ON DELETE CASCADE,
  requirement_id TEXT REFERENCES requirements(id),
  work_item_id TEXT REFERENCES work_items(id),
  item_type TEXT DEFAULT 'requirement',
  title TEXT NOT NULL,
  description TEXT,
  status TEXT DEFAULT 'todo',
  assignee_id TEXT REFERENCES users(id),
  story_points INTEGER,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_sprint_items_sprint_id ON sprint_items(sprint_id);
CREATE INDEX IF NOT EXISTS idx_sprint_items_requirement_id ON sprint_items(requirement_id);
CREATE INDEX IF NOT EXISTS idx_sprint_items_work_item_id ON sprint_items(work_item_id);

-- Test cases (depends on projects, requirements, work_items, users)
CREATE TABLE IF NOT EXISTS test_cases (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id),
  requirement_id TEXT REFERENCES requirements(id),
  work_item_id TEXT REFERENCES work_items(id),
  title TEXT NOT NULL,
  description TEXT,
  preconditions TEXT,
  steps TEXT,
  expected_result TEXT,
  priority TEXT DEFAULT 'medium',
  status TEXT DEFAULT 'draft',
  type TEXT DEFAULT 'functional',
  assignee_id TEXT REFERENCES users(id),
  ai_generated INTEGER DEFAULT 0,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_test_cases_project_id ON test_cases(project_id);
CREATE INDEX IF NOT EXISTS idx_test_cases_requirement_id ON test_cases(requirement_id);
CREATE INDEX IF NOT EXISTS idx_test_cases_work_item_id ON test_cases(work_item_id);

-- Issues (depends on projects, requirements, sprints, test_cases, releases, users)
CREATE TABLE IF NOT EXISTS issues (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id),
  issue_key TEXT NOT NULL UNIQUE,
  issue_type TEXT DEFAULT 'task',
  summary TEXT NOT NULL,
  description TEXT,
  status TEXT DEFAULT 'open',
  priority TEXT DEFAULT 'medium',
  severity TEXT,
  labels TEXT,
  environment TEXT,
  reproduction_steps TEXT,
  acceptance_criteria TEXT,
  story_points INTEGER,
  due_date INTEGER,
  ai_triage TEXT,
  requirement_id TEXT REFERENCES requirements(id),
  sprint_id TEXT REFERENCES sprints(id),
  test_case_id TEXT REFERENCES test_cases(id),
  release_id TEXT,
  assignee_id TEXT REFERENCES users(id),
  reporter_id TEXT REFERENCES users(id),
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_issues_project_id ON issues(project_id);
CREATE INDEX IF NOT EXISTS idx_issues_assignee_id ON issues(assignee_id);
CREATE INDEX IF NOT EXISTS idx_issues_reporter_id ON issues(reporter_id);
CREATE INDEX IF NOT EXISTS idx_issues_issue_key ON issues(issue_key);
CREATE INDEX IF NOT EXISTS idx_issues_status ON issues(status);

-- Releases (depends on projects, users)
CREATE TABLE IF NOT EXISTS releases (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id),
  name TEXT NOT NULL,
  version TEXT NOT NULL,
  description TEXT,
  status TEXT DEFAULT 'planning',
  target_date INTEGER,
  released_at INTEGER,
  owner_id TEXT REFERENCES users(id),
  release_notes TEXT,
  risk_summary TEXT,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_releases_project_id ON releases(project_id);

-- Release items (depends on releases, work_items, users)
CREATE TABLE IF NOT EXISTS release_items (
  id TEXT PRIMARY KEY,
  release_id TEXT NOT NULL REFERENCES releases(id) ON DELETE CASCADE,
  work_item_id TEXT REFERENCES work_items(id),
  title TEXT NOT NULL,
  status TEXT DEFAULT 'planned',
  owner_id TEXT REFERENCES users(id),
  notes TEXT,
  risk TEXT,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_release_items_release_id ON release_items(release_id);
CREATE INDEX IF NOT EXISTS idx_release_items_work_item_id ON release_items(work_item_id);

-- Comments (polymorphic - depends on users)
CREATE TABLE IF NOT EXISTS comments (
  id TEXT PRIMARY KEY,
  entity_type TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  author_id TEXT NOT NULL REFERENCES users(id),
  content TEXT NOT NULL,
  parent_id TEXT REFERENCES comments(id),
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_comments_entity_type ON comments(entity_type);
CREATE INDEX IF NOT EXISTS idx_comments_entity_id ON comments(entity_id);

-- Activity logs (depends on projects, users)
CREATE TABLE IF NOT EXISTS activity_logs (
  id TEXT PRIMARY KEY,
  project_id TEXT REFERENCES projects(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  action TEXT NOT NULL,
  entity_type TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  entity_title TEXT DEFAULT '',
  details TEXT,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_activity_logs_project_id ON activity_logs(project_id);
CREATE INDEX IF NOT EXISTS idx_activity_logs_user_id ON activity_logs(user_id);
CREATE INDEX IF NOT EXISTS idx_activity_logs_entity_id ON activity_logs(entity_id);

-- Approval requests (depends on projects, users)
CREATE TABLE IF NOT EXISTS approval_requests (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id),
  entity_type TEXT DEFAULT 'custom',
  entity_id TEXT,
  title TEXT NOT NULL,
  description TEXT,
  status TEXT DEFAULT 'pending',
  requester_id TEXT NOT NULL REFERENCES users(id),
  approver_id TEXT REFERENCES users(id),
  decision_notes TEXT,
  decided_at INTEGER,
  ai_review TEXT,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_approval_requests_project_id ON approval_requests(project_id);
CREATE INDEX IF NOT EXISTS idx_approval_requests_requester_id ON approval_requests(requester_id);

-- Audit logs (depends on users)
CREATE TABLE IF NOT EXISTS audit_logs (
  id TEXT PRIMARY KEY,
  user_id TEXT REFERENCES users(id),
  action TEXT NOT NULL,
  entity_type TEXT NOT NULL,
  entity_id TEXT,
  changes TEXT,
  ip_address TEXT,
  user_agent TEXT,
  created_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_user_id ON audit_logs(user_id);
CREATE INDEX IF NOT EXISTS idx_audit_logs_action ON audit_logs(action);
CREATE INDEX IF NOT EXISTS idx_audit_logs_entity_type ON audit_logs(entity_type);
CREATE INDEX IF NOT EXISTS idx_audit_logs_entity_id ON audit_logs(entity_id);

-- Attachments (polymorphic - depends on users)
CREATE TABLE IF NOT EXISTS attachments (
  id TEXT PRIMARY KEY,
  entity_type TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  uploaded_by TEXT NOT NULL REFERENCES users(id),
  filename TEXT NOT NULL,
  content_type TEXT NOT NULL,
  file_size INTEGER NOT NULL,
  storage_path TEXT NOT NULL,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_attachments_entity_type ON attachments(entity_type);
CREATE INDEX IF NOT EXISTS idx_attachments_entity_id ON attachments(entity_id);
CREATE INDEX IF NOT EXISTS idx_attachments_uploaded_by ON attachments(uploaded_by);

-- Wiki spaces (depends on projects)
CREATE TABLE IF NOT EXISTS wiki_spaces (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  description TEXT,
  icon TEXT,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

-- Wiki pages (depends on wiki_spaces, users)
CREATE TABLE IF NOT EXISTS wiki_pages (
  id TEXT PRIMARY KEY,
  space_id TEXT NOT NULL REFERENCES wiki_spaces(id) ON DELETE CASCADE,
  parent_id TEXT REFERENCES wiki_pages(id),
  title TEXT NOT NULL,
  content TEXT DEFAULT '',
  author_id TEXT NOT NULL REFERENCES users(id),
  sort_order INTEGER DEFAULT 0,
  is_archived INTEGER DEFAULT 0,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_wiki_pages_space_id ON wiki_pages(space_id);
CREATE INDEX IF NOT EXISTS idx_wiki_pages_parent_id ON wiki_pages(parent_id);

-- Wiki page versions (depends on wiki_pages, users)
CREATE TABLE IF NOT EXISTS wiki_page_versions (
  id TEXT PRIMARY KEY,
  page_id TEXT NOT NULL REFERENCES wiki_pages(id) ON DELETE CASCADE,
  content TEXT NOT NULL,
  version_number INTEGER NOT NULL,
  edited_by TEXT NOT NULL REFERENCES users(id),
  edit_summary TEXT,
  created_at INTEGER DEFAULT (unixepoch())
);

-- Wiki comments (depends on wiki_pages, users)
CREATE TABLE IF NOT EXISTS wiki_comments (
  id TEXT PRIMARY KEY,
  page_id TEXT NOT NULL REFERENCES wiki_pages(id) ON DELETE CASCADE,
  author_id TEXT NOT NULL REFERENCES users(id),
  content TEXT NOT NULL,
  parent_id TEXT REFERENCES wiki_comments(id),
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

-- Time logs (depends on projects, users, work_items)
CREATE TABLE IF NOT EXISTS time_logs (
  id TEXT PRIMARY KEY,
  project_id TEXT REFERENCES projects(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  work_item_id TEXT REFERENCES work_items(id),
  activity_type TEXT DEFAULT 'development',
  hours REAL NOT NULL,
  description TEXT,
  log_date INTEGER NOT NULL,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_time_logs_project_id ON time_logs(project_id);
CREATE INDEX IF NOT EXISTS idx_time_logs_user_id ON time_logs(user_id);
CREATE INDEX IF NOT EXISTS idx_time_logs_work_item_id ON time_logs(work_item_id);

-- Custom fields (depends on projects)
CREATE TABLE IF NOT EXISTS custom_fields (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  key TEXT NOT NULL,
  type TEXT NOT NULL,
  options TEXT,
  required INTEGER DEFAULT 0,
  default_value TEXT,
  sort_order INTEGER DEFAULT 0,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_custom_fields_project_id ON custom_fields(project_id);

-- Custom field values (depends on custom_fields, work_items)
CREATE TABLE IF NOT EXISTS custom_field_values (
  id TEXT PRIMARY KEY,
  custom_field_id TEXT NOT NULL REFERENCES custom_fields(id) ON DELETE CASCADE,
  work_item_id TEXT NOT NULL REFERENCES work_items(id) ON DELETE CASCADE,
  value_text TEXT,
  value_number REAL,
  value_date INTEGER,
  value_json TEXT,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_custom_field_values_custom_field_id ON custom_field_values(custom_field_id);
CREATE INDEX IF NOT EXISTS idx_custom_field_values_work_item_id ON custom_field_values(work_item_id);

-- Saved filters (depends on projects, users)
CREATE TABLE IF NOT EXISTS saved_filters (
  id TEXT PRIMARY KEY,
  project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users(id),
  name TEXT NOT NULL,
  filter_json TEXT NOT NULL,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

-- Notifications (depends on users)
CREATE TABLE IF NOT EXISTS notifications (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  message TEXT NOT NULL,
  channel TEXT DEFAULT 'in_app',
  status TEXT DEFAULT 'unread',
  entity_type TEXT,
  entity_id TEXT,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_notifications_user_id ON notifications(user_id);
CREATE INDEX IF NOT EXISTS idx_notifications_status ON notifications(status);

-- Notification preferences (depends on users)
CREATE TABLE IF NOT EXISTS notification_preferences (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  channel_type TEXT NOT NULL,
  enabled INTEGER DEFAULT 1,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

-- Repositories (depends on projects)
CREATE TABLE IF NOT EXISTS repositories (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  url TEXT NOT NULL,
  branch TEXT DEFAULT 'main',
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);

-- Re-enable foreign key enforcement
PRAGMA foreign_keys = ON;

-- ============================================================================
-- Dashboards (was missing from initial migration)
-- ============================================================================
CREATE TABLE IF NOT EXISTS dashboards (
  id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES users(id),
  project_id TEXT REFERENCES projects(id),
  name TEXT NOT NULL,
  is_shared INTEGER DEFAULT 0,
  layout TEXT,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);
CREATE INDEX IF NOT EXISTS idx_dashboards_owner_id ON dashboards(owner_id);
CREATE INDEX IF NOT EXISTS idx_dashboards_project_id ON dashboards(project_id);

CREATE TABLE IF NOT EXISTS dashboard_widgets (
  id TEXT PRIMARY KEY,
  dashboard_id TEXT NOT NULL REFERENCES dashboards(id) ON DELETE CASCADE,
  widget_type TEXT NOT NULL,
  title TEXT NOT NULL,
  config TEXT,
  position_x INTEGER DEFAULT 0,
  position_y INTEGER DEFAULT 0,
  width INTEGER DEFAULT 4,
  height INTEGER DEFAULT 3,
  created_at INTEGER DEFAULT (unixepoch()),
  updated_at INTEGER DEFAULT (unixepoch())
);
CREATE INDEX IF NOT EXISTS idx_dashboard_widgets_dashboard_id ON dashboard_widgets(dashboard_id);
