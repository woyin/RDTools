package migrate

import (
	"context"

	"github.com/jackc/pgx/v5"
)

func init() { steps["20261223_0044"] = wave3Automation0044 }

func wave3Automation0044(ctx context.Context, tx pgx.Tx, up bool) error {
	if up {
		return execSQL(ctx, tx, `
CREATE TABLE generic_automation_rules (
  id UUID PRIMARY KEY,
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  name VARCHAR(200) NOT NULL,
  trigger_event VARCHAR(80) NOT NULL,
  rql_condition TEXT NOT NULL DEFAULT '',
  actions JSONB NOT NULL DEFAULT '[]'::jsonb,
  is_active BOOLEAN NOT NULL DEFAULT true,
  created_by UUID REFERENCES users(id) ON DELETE SET NULL,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  updated_at TIMESTAMP NOT NULL DEFAULT now()
);
CREATE INDEX ix_generic_automation_rules_project ON generic_automation_rules(project_id);

CREATE TABLE generic_automation_executions (
  id UUID PRIMARY KEY,
  rule_id UUID NOT NULL REFERENCES generic_automation_rules(id) ON DELETE CASCADE,
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  trigger_event VARCHAR(80) NOT NULL,
  matched_items INTEGER NOT NULL DEFAULT 0,
  actions_executed INTEGER NOT NULL DEFAULT 0,
  dry_run BOOLEAN NOT NULL DEFAULT false,
  status VARCHAR(20) NOT NULL DEFAULT 'succeeded',
  summary TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMP NOT NULL DEFAULT now()
);
CREATE INDEX ix_generic_automation_executions_project ON generic_automation_executions(project_id, created_at DESC);
`)
	}
	return execSQL(ctx, tx, `
DROP TABLE IF EXISTS generic_automation_executions;
DROP TABLE IF EXISTS generic_automation_rules;
`)
}
