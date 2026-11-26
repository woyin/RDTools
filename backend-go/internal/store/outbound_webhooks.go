package store

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

const outboundWebhookJSON = `to_jsonb(w)-'secret' || jsonb_build_object('secret_configured',COALESCE(secret <> '',false),'headers',headers::jsonb,'events',events::jsonb)`

// OutboundWebhookPermission requires the integrations permission for action on
// projectID. It reads the grant matrix only.
func (s *Store) OutboundWebhookPermission(ctx context.Context, p authz.Principal, projectID, action string) error {
	return authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, authz.ResourceIntegrations, action)
}

// OutboundWebhookAccess resolves the webhook's project and then requires the
// integrations permission for action. It returns ErrNotFound for an unknown id.
func (s *Store) OutboundWebhookAccess(ctx context.Context, p authz.Principal, id, action string) error {
	var projectID string
	err := s.pool.QueryRow(ctx, `SELECT project_id FROM outbound_webhooks WHERE id=$1`, id).Scan(&projectID)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrNotFound
	}
	if err != nil {
		return err
	}
	return s.OutboundWebhookPermission(ctx, p, projectID, action)
}

func outboundWebhookRows(rows pgx.Rows, err error) ([]json.RawMessage, error) {
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[json.RawMessage])
}

// ListOutboundWebhooks lists a project's webhooks, newest first, as JSON. It
// is read-only and performs no permission check.
func (s *Store) ListOutboundWebhooks(ctx context.Context, projectID string) ([]json.RawMessage, error) {
	return outboundWebhookRows(s.pool.Query(ctx, `SELECT `+outboundWebhookJSON+` FROM outbound_webhooks w WHERE project_id=$1 ORDER BY created_at DESC`, projectID))
}

// SaveOutboundWebhook creates a webhook when id is empty, otherwise patches the
// webhook with that id. Only keys present in fields are changed on update, and
// updated_at moves only when fields is non-empty. It is one statement without an
// explicit transaction and returns ErrNotFound for an unknown id.
func (s *Store) SaveOutboundWebhook(ctx context.Context, projectID, id string, fields map[string]any) (json.RawMessage, error) {
	raw, err := json.Marshal(fields)
	if err != nil {
		return nil, err
	}
	var result json.RawMessage
	if id == "" {
		err = s.pool.QueryRow(ctx, `WITH input AS (SELECT $2::jsonb AS j)
  INSERT INTO outbound_webhooks AS w (id,project_id,name,url,secret,events,headers,enabled)
  SELECT gen_random_uuid(),$1,j->>'name',j->>'url',j->>'secret',NULLIF(j->>'events','[]'),NULLIF(j->>'headers','{}'),COALESCE((j->>'enabled')::boolean,true)
  FROM input RETURNING `+outboundWebhookJSON, projectID, raw).Scan(&result)
	} else {
		err = s.pool.QueryRow(ctx, `WITH input AS (SELECT $2::jsonb AS j)
  UPDATE outbound_webhooks AS w SET
   name=CASE WHEN j?'name' THEN j->>'name' ELSE name END,
   url=CASE WHEN j?'url' THEN j->>'url' ELSE url END,
   secret=CASE WHEN j?'secret' THEN j->>'secret' ELSE secret END,
   events=CASE WHEN j?'events' THEN j->>'events' ELSE events END,
   headers=CASE WHEN j?'headers' THEN j->>'headers' ELSE headers END,
   enabled=CASE WHEN j?'enabled' THEN (j->>'enabled')::boolean ELSE enabled END,
   updated_at=CASE WHEN j <> '{}'::jsonb THEN now() ELSE updated_at END
  FROM input WHERE id=$1 RETURNING `+outboundWebhookJSON, id, raw).Scan(&result)
	}
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	return result, err
}

// DeleteOutboundWebhook removes the webhook and its delivery logs in one
// statement. It returns ErrNotFound when no webhook matched.
func (s *Store) DeleteOutboundWebhook(ctx context.Context, id string) error {
	tag, err := s.pool.Exec(ctx, `WITH removed AS (DELETE FROM webhook_delivery_logs WHERE webhook_id=$1) DELETE FROM outbound_webhooks WHERE id=$1`, id)
	if err == nil && tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	return err
}

// OutboundWebhookLogs pages a webhook's delivery logs, newest first. It is
// read-only and performs no permission check.
func (s *Store) OutboundWebhookLogs(ctx context.Context, id string, limit, offset int) ([]json.RawMessage, error) {
	return outboundWebhookRows(s.pool.Query(ctx, `SELECT to_jsonb(l)-'updated_at' FROM webhook_delivery_logs l WHERE webhook_id=$1 ORDER BY created_at DESC,id DESC LIMIT $2 OFFSET $3`, id, limit, offset))
}

type outboundWebhookTarget struct {
	id, url                 string
	secret, events, headers *string
}

func (s *Store) projectOutboundWebhookTargets(ctx context.Context, projectID string) ([]outboundWebhookTarget, error) {
	rows, err := s.pool.Query(ctx, `SELECT id,url,secret,events,headers FROM outbound_webhooks WHERE project_id=$1 AND enabled IS TRUE`, projectID)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, func(row pgx.CollectableRow) (outboundWebhookTarget, error) {
		var t outboundWebhookTarget
		err := row.Scan(&t.id, &t.url, &t.secret, &t.events, &t.headers)
		return t, err
	})
}

func (s *Store) recordOutboundWebhookDelivery(ctx context.Context, id, event, payload string, result OutboundWebhookResult, attempts int) (json.RawMessage, error) {
	var row json.RawMessage
	err := s.pool.QueryRow(ctx, `INSERT INTO webhook_delivery_logs AS l (id,webhook_id,event_type,payload,status_code,response_body,success,attempts,delivered_at)
 VALUES (gen_random_uuid(),$1,$2,$3,$4,$5,$6,$7,CASE WHEN $6 THEN now() ELSE NULL END) RETURNING to_jsonb(l)-'updated_at'`,
		id, event, payload, result.StatusCode, result.ResponseBody, result.Success, attempts).Scan(&row)
	return row, err
}
