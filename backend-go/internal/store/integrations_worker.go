package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"

	"github.com/jackc/pgx/v5"
)

// IntegrationDelivery contains the provider payload and integration configuration used by a delivery worker.
type IntegrationDelivery struct {
	ID, Project, Integration, Provider, DeliveryID, Event string
	Payload                                               map[string]any
	Config                                                *string
}

// ProcessOneIntegrationDelivery claims and processes one eligible integration delivery.
func (s *Store) ProcessOneIntegrationDelivery(ctx context.Context, worker string) (bool, error) {
	return s.processOneIntegrationDelivery(ctx, worker, DispatchIntegrationDelivery)
}

func (s *Store) processOneIntegrationDelivery(ctx context.Context, worker string, dispatch func(context.Context, pgx.Tx, IntegrationDelivery) error) (bool, error) {
	var id, token string
	var attempts int
	err := s.pool.QueryRow(ctx, `WITH next AS (
 SELECT id FROM delivery_webhook_events WHERE (status IN ('received','retryable') AND available_at<=now()) OR (status='processing' AND lease_expires_at<=now())
 ORDER BY available_at,id LIMIT 1 FOR UPDATE SKIP LOCKED
 ) UPDATE delivery_webhook_events AS e SET status='processing',attempt_count=attempt_count+1,lease_owner=left($1,120),
 lease_token=gen_random_uuid(),lease_expires_at=now()+interval '600 seconds',error_detail=NULL,updated_at=now()
 FROM next WHERE e.id=next.id RETURNING e.id,e.lease_token,e.attempt_count`, worker).Scan(&id, &token, &attempts)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	err = s.applyIntegrationDelivery(ctx, id, token, dispatch)
	if err == nil {
		return true, nil
	}
	_, persistErr := s.pool.Exec(ctx, `UPDATE delivery_webhook_events SET
 status=CASE WHEN $3>=5 THEN 'dead_letter' ELSE 'retryable' END,
 available_at=CASE WHEN $3<5 THEN now()+make_interval(secs=>least(30*power(2,$3-1),300)) ELSE available_at END,
 payload_expires_at=CASE WHEN $3>=5 THEN now()+interval '30 days' ELSE NULL END,
 error_detail=left($4,100),lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL,updated_at=now()
 WHERE id=$1 AND lease_token=$2 AND status='processing'`, id, token, attempts, fmt.Sprintf("%T", err))
	return true, persistErr
}

func (s *Store) applyIntegrationDelivery(ctx context.Context, id, token string, dispatch func(context.Context, pgx.Tx, IntegrationDelivery) error) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	delivery := IntegrationDelivery{ID: id}
	var body *string
	err = tx.QueryRow(ctx, `SELECT e.integration_id,i.project_id,e.provider,e.delivery_id,e.event_type,e.payload,i.config
 FROM delivery_webhook_events e JOIN integrations i ON i.id=e.integration_id
 WHERE e.id=$1 AND e.lease_token=$2 AND e.status='processing' AND e.lease_expires_at>clock_timestamp() FOR UPDATE OF e`, id, token).Scan(
		&delivery.Integration, &delivery.Project, &delivery.Provider, &delivery.DeliveryID, &delivery.Event, &body, &delivery.Config)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	if body == nil {
		return errors.New("delivery_payload_missing")
	}
	decoder := json.NewDecoder(strings.NewReader(*body))
	decoder.UseNumber()
	if err := decoder.Decode(&delivery.Payload); err != nil {
		return err
	}
	if err := dispatch(ctx, tx, delivery); err != nil {
		return err
	}
	tag, err := tx.Exec(ctx, `UPDATE delivery_webhook_events SET status='processed',processed_at=clock_timestamp(),
 payload_expires_at=clock_timestamp()+interval '30 days',lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL,error_detail=NULL,updated_at=now()
 WHERE id=$1 AND lease_token=$2 AND lease_expires_at>clock_timestamp()`, id, token)
	if err != nil {
		return err
	}
	if tag.RowsAffected() != 1 {
		return errors.New("delivery_lease_lost")
	}
	return tx.Commit(ctx)
}

// PurgeExpiredIntegrationPayloads clears retained webhook payloads past their retention deadline.
func (s *Store) PurgeExpiredIntegrationPayloads(ctx context.Context) (int64, error) {
	tag, err := s.pool.Exec(ctx, `UPDATE delivery_webhook_events SET payload=NULL,updated_at=now() WHERE payload IS NOT NULL AND payload_expires_at<=now() AND status IN ('processed','dead_letter')`)
	return tag.RowsAffected(), err
}

// RecordIntegrationEvent persists a normalized event for an integration.
func RecordIntegrationEvent(ctx context.Context, tx pgx.Tx, integration, event string, external any, payload, result any, processed bool) error {
	var body, detail *string
	if payload != nil {
		raw, err := json.Marshal(payload)
		if err != nil {
			return err
		}
		text := string(raw)
		body = &text
	}
	if result != nil {
		raw, err := json.Marshal(result)
		if err != nil {
			return err
		}
		text := string(raw)
		detail = &text
	}
	if external != nil {
		external = fmt.Sprint(external)
	}
	_, err := tx.Exec(ctx, `INSERT INTO integration_events (id,integration_id,event_type,external_id,payload,processed,result)
 VALUES(gen_random_uuid(),$1,$2,$3,$4,$5,$6)`, integration, event, external, body, processed, detail)
	return err
}
