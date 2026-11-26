package store

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
)

// IntegrationWebhook carries the integration metadata used to receive webhook deliveries.
type IntegrationWebhook struct {
	Platform, Token string
	Enabled         bool
	Config          *string
}

// IntegrationWebhook resolves the integration settings used by the webhook receiver.
func (s *Store) IntegrationWebhook(ctx context.Context, id string) (IntegrationWebhook, error) {
	var integration IntegrationWebhook
	err := s.pool.QueryRow(ctx, `SELECT integration_type,webhook_token,COALESCE(enabled,false),config FROM integrations WHERE id=$1`, id).Scan(&integration.Platform, &integration.Token, &integration.Enabled, &integration.Config)
	if errors.Is(err, pgx.ErrNoRows) {
		return integration, ErrNotFound
	}
	return integration, err
}

// ReceiveIntegrationWebhook persists an inbound delivery using the provider delivery identity for deduplication.
func (s *Store) ReceiveIntegrationWebhook(ctx context.Context, id, platform, deliveryID, event, payload, hash, legacyHash string) (string, bool, error) {
	var status string
	err := s.pool.QueryRow(ctx, `INSERT INTO delivery_webhook_events (id,integration_id,provider,delivery_id,event_type,payload_hash,payload,status)
 VALUES(gen_random_uuid(),$1,$2,$3,$4,$5,$6,'received') ON CONFLICT(integration_id,delivery_id) DO NOTHING RETURNING status`, id, platform, deliveryID, event, hash, payload).Scan(&status)
	if !errors.Is(err, pgx.ErrNoRows) {
		return status, false, err
	}
	var storedHash string
	var purged bool
	err = s.pool.QueryRow(ctx, `SELECT status,payload_hash,payload IS NULL FROM delivery_webhook_events WHERE integration_id=$1 AND delivery_id=$2`, id, deliveryID).Scan(&status, &storedHash, &purged)
	if err != nil {
		return status, false, err
	}
	if storedHash != hash && !(purged && status == "processed" && storedHash == legacyHash) {
		return "", false, ProjectCRUDDetailError{Status: 409, Detail: "Webhook delivery ID 已对应其他内容"}
	}
	return status, true, nil
}
