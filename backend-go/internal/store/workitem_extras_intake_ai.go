package store

import (
	"context"
	"encoding/json"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// EnsureWorkItemIntakeAllowed reports whether the principal may create items in
// the project and the project still enables the requirement.create AI feature.
// It only reads and returns an ai.Error with CodeFeatureDisabled otherwise.
func (s *Store) EnsureWorkItemIntakeAllowed(ctx context.Context, p authz.Principal, project string) error {
	if err := authz.EnsureProjectPermission(ctx, s, p, &project, authz.ResourceWorkItems, authz.ActionCreate); err != nil {
		return err
	}
	features, err := s.ProjectAIFeatures(ctx, project)
	if err != nil {
		return err
	}
	for _, feature := range features {
		if feature.ID == "requirement.create" && !feature.Enabled {
			return &ai.Error{Code: ai.CodeFeatureDisabled, Message: "该项目已禁用此 AI 功能"}
		}
	}
	return nil
}

// SaveWorkItemIntake creates the item and stores the intake source with the AI
// suggestion in one transaction. It returns the item and the new source id.
func (s *Store) SaveWorkItemIntake(ctx context.Context, p authz.Principal, input WorkItemCreate, source, raw string, url, reference *string, suggestion map[string]any) (WorkItem, string, error) {
	encoded, err := json.Marshal(suggestion)
	if err != nil {
		return WorkItem{}, "", err
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return WorkItem{}, "", err
	}
	defer tx.Rollback(ctx)
	item, err := s.CreateWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, input)
	if err != nil {
		return WorkItem{}, "", err
	}
	var id string
	err = tx.QueryRow(ctx, `INSERT INTO intake_sources(id,work_item_id,source_type,raw_text,source_url,source_reference,created_by_id,ai_suggestion) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,$5,$6::uuid,$7) RETURNING id::text`, item.ID, source, raw, url, reference, p.UserID, string(encoded)).Scan(&id)
	if err != nil {
		return WorkItem{}, "", err
	}
	return item, id, tx.Commit(ctx)
}
