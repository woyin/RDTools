package migrate

import (
	"context"

	"github.com/jackc/pgx/v5"
)

func init() { steps["20261223_0043"] = wave2Governance0043 }

func wave2Governance0043(ctx context.Context, tx pgx.Tx, up bool) error {
	if up {
		return execSQL(ctx, tx, `
ALTER TABLE executor_capacities
  ADD COLUMN IF NOT EXISTS review_hours_per_day DOUBLE PRECISION NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS verification_hours_per_day DOUBLE PRECISION NOT NULL DEFAULT 0;

ALTER TABLE kanban_boards
  ADD COLUMN IF NOT EXISTS sle_days INTEGER,
  ADD COLUMN IF NOT EXISTS sle_percentile INTEGER NOT NULL DEFAULT 85;

ALTER TABLE kanban_columns
  ADD COLUMN IF NOT EXISTS enforce_wip_hard BOOLEAN NOT NULL DEFAULT false;

CREATE TABLE portfolio_ai_policies (
  id UUID PRIMARY KEY,
  portfolio_id UUID NOT NULL UNIQUE REFERENCES portfolios(id) ON DELETE CASCADE,
  approved_tools JSONB NOT NULL DEFAULT '[]'::jsonb,
  data_boundary_rules TEXT NOT NULL DEFAULT '',
  license_compliance_owner VARCHAR(200) NOT NULL DEFAULT '',
  default_dod_clauses JSONB NOT NULL DEFAULT '["independent_code_review","independent_seen_red_test","contract_verified"]'::jsonb,
  review_cadence_days INTEGER NOT NULL DEFAULT 30,
  version INTEGER NOT NULL DEFAULT 1,
  updated_by UUID REFERENCES users(id) ON DELETE SET NULL,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  updated_at TIMESTAMP NOT NULL DEFAULT now()
);

CREATE TABLE im_callback_events (
  id UUID PRIMARY KEY,
  integration_id UUID REFERENCES integrations(id) ON DELETE SET NULL,
  platform VARCHAR(30) NOT NULL,
  idempotency_key VARCHAR(120) NOT NULL UNIQUE,
  action_type VARCHAR(50) NOT NULL,
  entity_type VARCHAR(50) NOT NULL DEFAULT '',
  entity_id VARCHAR(100) NOT NULL DEFAULT '',
  actor_external_id VARCHAR(200) NOT NULL DEFAULT '',
  payload JSONB NOT NULL DEFAULT '{}'::jsonb,
  status VARCHAR(20) NOT NULL DEFAULT 'processed',
  result_message TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMP NOT NULL DEFAULT now()
);
CREATE INDEX ix_im_callback_events_created ON im_callback_events(created_at DESC);
`)
	}
	return execSQL(ctx, tx, `
DROP TABLE IF EXISTS im_callback_events;
DROP TABLE IF EXISTS portfolio_ai_policies;
ALTER TABLE kanban_columns DROP COLUMN IF EXISTS enforce_wip_hard;
ALTER TABLE kanban_boards DROP COLUMN IF EXISTS sle_percentile, DROP COLUMN IF EXISTS sle_days;
ALTER TABLE executor_capacities DROP COLUMN IF EXISTS verification_hours_per_day, DROP COLUMN IF EXISTS review_hours_per_day;
`)
}
