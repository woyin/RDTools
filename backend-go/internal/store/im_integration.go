package store

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// IMIntegrationDestination carries the destination used to route an integration message.
type IMIntegrationDestination struct {
	Platform   string
	WebhookURL string `json:"webhook_url"`
	Secret     string `json:"secret"`
}

// IMIntegrationDestination resolves the configured destination for an integration.
func (s *Store) IMIntegrationDestination(ctx context.Context, p authz.Principal, id string) (IMIntegrationDestination, error) {
	var destination IMIntegrationDestination
	var projectID, platform string
	var config *string
	err := s.pool.QueryRow(ctx, `SELECT project_id,integration_type,config FROM integrations WHERE id=$1`, id).Scan(&projectID, &platform, &config)
	if errors.Is(err, pgx.ErrNoRows) {
		return destination, ErrNotFound
	}
	if err != nil {
		return destination, err
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, authz.ResourceIntegrations, authz.ActionEdit); err != nil {
		return destination, err
	}
	if config != nil && json.Unmarshal([]byte(*config), &destination) != nil {
		destination = IMIntegrationDestination{}
	}
	destination.Platform = platform
	return destination, nil
}
