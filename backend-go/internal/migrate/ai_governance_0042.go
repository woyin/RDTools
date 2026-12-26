package migrate

import (
	"context"

	"github.com/jackc/pgx/v5"
)

func init() { steps["20261223_0042"] = aiGovernance0042 }

func aiGovernance0042(ctx context.Context, tx pgx.Tx, up bool) error {
	if up {
		return execSQL(ctx, tx, `
CREATE TABLE work_item_spec_gates (
  work_item_id UUID PRIMARY KEY REFERENCES work_items(id) ON DELETE CASCADE,
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  problem_statement TEXT NOT NULL DEFAULT '',
  acceptance_criteria TEXT NOT NULL DEFAULT '',
  non_goals TEXT NOT NULL DEFAULT '',
  success_metrics TEXT NOT NULL DEFAULT '',
  context_links JSONB NOT NULL DEFAULT '[]'::jsonb,
  ai_involvement VARCHAR(30) NOT NULL DEFAULT 'none',
  ai_tool_used VARCHAR(100) NOT NULL DEFAULT '',
  human_reviewed_by UUID REFERENCES users(id) ON DELETE SET NULL,
  human_reviewed_at TIMESTAMP,
  confirmed_by UUID REFERENCES users(id) ON DELETE SET NULL,
  confirmed_at TIMESTAMP,
  revision INTEGER NOT NULL DEFAULT 1,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  updated_at TIMESTAMP NOT NULL DEFAULT now()
);
CREATE INDEX ix_work_item_spec_gates_project_id ON work_item_spec_gates(project_id);

CREATE TABLE shared_contexts (
  id UUID PRIMARY KEY,
  portfolio_id UUID REFERENCES portfolios(id) ON DELETE CASCADE,
  project_id UUID REFERENCES projects(id) ON DELETE CASCADE,
  title VARCHAR(200) NOT NULL,
  category VARCHAR(50) NOT NULL DEFAULT 'domain_rule',
  content TEXT NOT NULL DEFAULT '',
  source_url VARCHAR(1000) NOT NULL DEFAULT '',
  version INTEGER NOT NULL DEFAULT 1,
  is_active BOOLEAN NOT NULL DEFAULT true,
  created_by UUID REFERENCES users(id) ON DELETE SET NULL,
  updated_by UUID REFERENCES users(id) ON DELETE SET NULL,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  updated_at TIMESTAMP NOT NULL DEFAULT now()
);
CREATE INDEX ix_shared_contexts_project_id ON shared_contexts(project_id);
CREATE INDEX ix_shared_contexts_portfolio_id ON shared_contexts(portfolio_id);

CREATE TABLE project_dod_policies (
  id UUID PRIMARY KEY,
  project_id UUID NOT NULL UNIQUE REFERENCES projects(id) ON DELETE CASCADE,
  portfolio_id UUID REFERENCES portfolios(id) ON DELETE SET NULL,
  enabled_clauses JSONB NOT NULL DEFAULT '["independent_code_review","independent_seen_red_test","contract_verified"]'::jsonb,
  enforce_on_done BOOLEAN NOT NULL DEFAULT true,
  require_spec_gate_on_start BOOLEAN NOT NULL DEFAULT false,
  max_pending_reviews_warn INTEGER NOT NULL DEFAULT 5,
  max_pending_reviews_crit INTEGER NOT NULL DEFAULT 10,
  rework_rate_warn_pct DOUBLE PRECISION NOT NULL DEFAULT 15.0,
  rework_rate_crit_pct DOUBLE PRECISION NOT NULL DEFAULT 25.0,
  updated_by UUID REFERENCES users(id) ON DELETE SET NULL,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  updated_at TIMESTAMP NOT NULL DEFAULT now()
);

CREATE TABLE work_item_dod_checks (
  id UUID PRIMARY KEY,
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  work_item_id UUID NOT NULL REFERENCES work_items(id) ON DELETE CASCADE,
  clause_key VARCHAR(64) NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'pending',
  author_id UUID REFERENCES users(id) ON DELETE SET NULL,
  verifier_id UUID REFERENCES users(id) ON DELETE SET NULL,
  seen_red_ref VARCHAR(500) NOT NULL DEFAULT '',
  evidence_url VARCHAR(2000) NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  verified_at TIMESTAMP,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  updated_at TIMESTAMP NOT NULL DEFAULT now(),
  CONSTRAINT uq_work_item_dod_clause UNIQUE (work_item_id, clause_key)
);
CREATE INDEX ix_work_item_dod_checks_project_id ON work_item_dod_checks(project_id);
CREATE INDEX ix_work_item_dod_checks_work_item_id ON work_item_dod_checks(work_item_id);

CREATE TABLE dod_gate_events (
  id UUID PRIMARY KEY,
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  work_item_id UUID NOT NULL REFERENCES work_items(id) ON DELETE CASCADE,
  gate_type VARCHAR(20) NOT NULL,
  outcome VARCHAR(20) NOT NULL,
  missing_clauses JSONB NOT NULL DEFAULT '[]'::jsonb,
  target_status VARCHAR(50) NOT NULL DEFAULT '',
  actor_id UUID REFERENCES users(id) ON DELETE SET NULL,
  reason TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMP NOT NULL DEFAULT now()
);
CREATE INDEX ix_dod_gate_events_project_created ON dod_gate_events(project_id, created_at DESC);
CREATE INDEX ix_dod_gate_events_work_item_id ON dod_gate_events(work_item_id);

CREATE TABLE pr_review_metrics (
  id UUID PRIMARY KEY,
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  work_item_id UUID REFERENCES work_items(id) ON DELETE SET NULL,
  repository_name VARCHAR(255) NOT NULL DEFAULT '',
  pr_number INTEGER NOT NULL,
  pr_url VARCHAR(1000) NOT NULL DEFAULT '',
  author_id UUID REFERENCES users(id) ON DELETE SET NULL,
  reviewer_id UUID REFERENCES users(id) ON DELETE SET NULL,
  ai_assisted BOOLEAN NOT NULL DEFAULT false,
  state VARCHAR(20) NOT NULL DEFAULT 'open',
  opened_at TIMESTAMP NOT NULL DEFAULT now(),
  merged_at TIMESTAMP,
  lines_changed INTEGER NOT NULL DEFAULT 0,
  rework_lines_14d INTEGER NOT NULL DEFAULT 0,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  updated_at TIMESTAMP NOT NULL DEFAULT now(),
  CONSTRAINT uq_pr_review_metrics_repo_pr UNIQUE (project_id, repository_name, pr_number)
);
CREATE INDEX ix_pr_review_metrics_project_state ON pr_review_metrics(project_id, state);
CREATE INDEX ix_pr_review_metrics_project_opened ON pr_review_metrics(project_id, opened_at DESC);
`)
	}
	return execSQL(ctx, tx, `
DROP TABLE IF EXISTS pr_review_metrics;
DROP TABLE IF EXISTS dod_gate_events;
DROP TABLE IF EXISTS work_item_dod_checks;
DROP TABLE IF EXISTS project_dod_policies;
DROP TABLE IF EXISTS shared_contexts;
DROP TABLE IF EXISTS work_item_spec_gates;
`)
}
