package migrate

import (
	"context"

	"github.com/jackc/pgx/v5"
)

// wave8SCIMExternal0050 separates the SCIM-provisioned externalId from the
// OAuth/OIDC login binding that previously shared users.external_id. Before
// this step an IdP SCIM upsert and a P07 OAuth rebind overwrote each other on
// the same UNIQUE column, silently breaking SSO or leaking the issuer|sub
// login binding back to the SCIM client.
func init() { steps["20261225_0050"] = wave8SCIMExternal0050 }

func wave8SCIMExternal0050(ctx context.Context, tx pgx.Tx, up bool) error {
	if up {
		return execSQL(ctx, tx, wave8SCIMExternal0050Up)
	}
	if err := execSQL(ctx, tx, wave8SCIMExternal0050Lock); err != nil {
		return err
	}
	for _, check := range wave8SCIMExternal0050Guards {
		if err := refuse(ctx, tx, check[0], check[1]); err != nil {
			return err
		}
	}
	return execSQL(ctx, tx, wave8SCIMExternal0050Down)
}

// wave8SCIMExternal0050Up adds the SCIM identifier column and backfills only
// identifiers that can be proven to be SCIM externalIds. An OAuth login binding
// (provider:subject) is never copied into the SCIM column, and an ambiguous or
// duplicated value is left untouched in external_id so the migration can never
// silently mis-bind an account. Values proven by the SCIM provision audit or
// sync log are moved out of the login column when they occupy it.
var wave8SCIMExternal0050Up = `
ALTER TABLE users ADD COLUMN scim_external_id VARCHAR(255);

WITH evidence AS (
  SELECT DISTINCT u.id AS user_id, a.ext
  FROM users u
  JOIN LATERAL (
    SELECT (changes::jsonb->>'external_id') AS ext
    FROM audit_logs
    WHERE action = 'scim.user.provision'
      AND entity_id = u.id::text
      AND changes LIKE '{%'
      AND coalesce(changes::jsonb->>'external_id','') <> ''
    ORDER BY created_at DESC
    LIMIT 1
  ) a ON true
  UNION
  SELECT u.id AS user_id, l.external_id AS ext
  FROM users u
  JOIN scim_sync_logs l
    ON l.username = u.username AND l.operation = 'upsert' AND l.status = 'succeeded'
  WHERE l.external_id <> ''
),
candidates AS (
  SELECT e.user_id, e.ext
  FROM evidence e
  WHERE e.ext NOT LIKE 'oidc:%'
    AND e.ext NOT LIKE 'github:%'
    AND e.ext NOT LIKE 'microsoft:%'
    AND (SELECT count(*) FROM evidence other WHERE other.ext = e.ext) = 1
    AND NOT EXISTS (SELECT 1 FROM users o WHERE o.id <> e.user_id AND o.external_id = e.ext)
)
UPDATE users u
SET scim_external_id = c.ext,
    external_id = CASE WHEN u.external_id = c.ext THEN NULL ELSE u.external_id END
FROM candidates c
WHERE u.id = c.user_id;

CREATE UNIQUE INDEX uq_users_scim_external_id ON users (scim_external_id) WHERE scim_external_id IS NOT NULL;
`

var wave8SCIMExternal0050Lock = `
LOCK TABLE users IN ACCESS EXCLUSIVE MODE
`

var wave8SCIMExternal0050Guards = [][2]string{
	{"SELECT EXISTS(SELECT 1 FROM users WHERE external_id IS NOT NULL AND scim_external_id IS NOT NULL)", "cannot roll back SCIM/OIDC separation while accounts hold both a login binding and a SCIM externalId"},
	{"SELECT EXISTS(SELECT 1 FROM users u JOIN users o ON o.id <> u.id AND o.external_id = u.scim_external_id WHERE u.scim_external_id IS NOT NULL)", "cannot roll back SCIM/OIDC separation while a SCIM externalId collides with another login binding"},
}

var wave8SCIMExternal0050Down = `
UPDATE users SET external_id = coalesce(external_id, scim_external_id) WHERE scim_external_id IS NOT NULL;
DROP INDEX IF EXISTS uq_users_scim_external_id;
ALTER TABLE users DROP COLUMN IF EXISTS scim_external_id;
`
