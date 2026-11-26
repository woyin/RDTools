package store

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

const integrationResponseSQL = `to_jsonb(i)-'webhook_token' || jsonb_build_object('config',NULLIF(config,'')::jsonb)`

// IntegrationPermission checks project permission for the requested integration operation.
func (s *Store) IntegrationPermission(ctx context.Context, p authz.Principal, id, action string) error {
	return authz.EnsureProjectPermission(ctx, s.pool, p, &id, authz.ResourceIntegrations, action)
}

// ListIntegrations returns a project's integration configurations.
func (s *Store) ListIntegrations(ctx context.Context, project string) ([]json.RawMessage, error) {
	rows, err := s.pool.Query(ctx, `SELECT `+integrationResponseSQL+` FROM integrations i WHERE project_id=$1 ORDER BY created_at DESC`, project)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[json.RawMessage])
}

func scanIntegration(row pgx.Row) (json.RawMessage, error) {
	var result json.RawMessage
	err := row.Scan(&result)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	return result, err
}

// CreateIntegration stores a new integration configuration for a project.
func (s *Store) CreateIntegration(ctx context.Context, project, platform, name string, config map[string]any) (json.RawMessage, error) {
	var secret [32]byte
	if _, err := rand.Read(secret[:]); err != nil {
		return nil, err
	}
	raw, err := json.Marshal(config)
	if err != nil {
		return nil, err
	}
	if len(config) == 0 {
		raw = nil
	}
	return scanIntegration(s.pool.QueryRow(ctx, `INSERT INTO integrations AS i (id,project_id,integration_type,name,config,webhook_token,enabled)
 VALUES (gen_random_uuid(),$1,$2,$3,$4,$5,true) RETURNING `+integrationResponseSQL+` || jsonb_build_object('webhook_token',webhook_token)`, project, platform, name, raw, hex.EncodeToString(secret[:])))
}

// IntegrationProject resolves the project that owns an integration.
func (s *Store) IntegrationProject(ctx context.Context, id string) (string, error) {
	var project string
	err := s.pool.QueryRow(ctx, `SELECT project_id FROM integrations WHERE id=$1`, id).Scan(&project)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", ErrNotFound
	}
	return project, err
}

// GetIntegration retrieves an integration's stored representation.
func (s *Store) GetIntegration(ctx context.Context, id string) (json.RawMessage, error) {
	return scanIntegration(s.pool.QueryRow(ctx, `SELECT `+integrationResponseSQL+` FROM integrations i WHERE id=$1`, id))
}

// UpdateIntegration applies changes to an integration configuration.
func (s *Store) UpdateIntegration(ctx context.Context, id string, fields map[string]any) (json.RawMessage, error) {
	raw, err := json.Marshal(fields)
	if err != nil {
		return nil, err
	}
	return scanIntegration(s.pool.QueryRow(ctx, `WITH input AS (SELECT $2::jsonb AS j) UPDATE integrations AS i SET
 name=CASE WHEN j?'name' THEN j->>'name' ELSE name END,
 config=CASE WHEN j?'config' THEN j->>'config' ELSE config END,
 enabled=CASE WHEN j?'enabled' THEN (j->>'enabled')::boolean ELSE enabled END,
 updated_at=CASE WHEN j <> '{}'::jsonb THEN now() ELSE updated_at END
 FROM input WHERE id=$1 RETURNING `+integrationResponseSQL, id, raw))
}

// SyncIntegration updates the synchronization state of an integration.
func (s *Store) SyncIntegration(ctx context.Context, id string) (json.RawMessage, error) {
	return scanIntegration(s.pool.QueryRow(ctx, `UPDATE integrations AS i SET last_sync_at=timezone('UTC',now()),updated_at=now() WHERE id=$1 RETURNING `+integrationResponseSQL, id))
}

// DeleteIntegration removes the integration configuration.
func (s *Store) DeleteIntegration(ctx context.Context, id string) error {
	tag, err := s.pool.Exec(ctx, `WITH removed AS (DELETE FROM integration_events WHERE integration_id=$1) DELETE FROM integrations WHERE id=$1`, id)
	if err == nil && tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	return err
}

// IntegrationEvents lists events for the requested integration.
func (s *Store) IntegrationEvents(ctx context.Context, id string, limit, offset int) ([]json.RawMessage, error) {
	rows, err := s.pool.Query(ctx, `SELECT to_jsonb(e)-'updated_at' FROM integration_events e WHERE integration_id=$1 ORDER BY created_at DESC,id DESC LIMIT $2 OFFSET $3`, id, limit, offset)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[json.RawMessage])
}
