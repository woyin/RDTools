package migrate

import (
	"context"

	"github.com/jackc/pgx/v5"
)

func init() { steps["20261223_0046"] = wave5Enterprise0046 }

func wave5Enterprise0046(ctx context.Context, tx pgx.Tx, up bool) error {
	if up {
		return execSQL(ctx, tx, `
CREATE TABLE organizations (
  id UUID PRIMARY KEY,
  slug VARCHAR(80) NOT NULL UNIQUE,
  name VARCHAR(200) NOT NULL,
  isolation_mode VARCHAR(30) NOT NULL DEFAULT 'portfolio_logical',
  scim_enabled BOOLEAN NOT NULL DEFAULT false,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  updated_at TIMESTAMP NOT NULL DEFAULT now()
);

CREATE TABLE organization_portfolios (
  organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  portfolio_id UUID NOT NULL REFERENCES portfolios(id) ON DELETE CASCADE,
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  PRIMARY KEY (organization_id, portfolio_id)
);

CREATE TABLE scim_sync_logs (
  id UUID PRIMARY KEY,
  external_id VARCHAR(200) NOT NULL,
  username VARCHAR(100) NOT NULL,
  operation VARCHAR(30) NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'succeeded',
  detail TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMP NOT NULL DEFAULT now()
);
CREATE INDEX ix_scim_sync_logs_created ON scim_sync_logs(created_at DESC);
`)
	}
	return execSQL(ctx, tx, `
DROP TABLE IF EXISTS scim_sync_logs;
DROP TABLE IF EXISTS organization_portfolios;
DROP TABLE IF EXISTS organizations;
`)
}
