package store

import (
	"context"
	"errors"
	"net/http"

	"github.com/jackc/pgx/v5"
)

// AIFeatureIDs mirrors ai/features.py::AI_FEATURES order. The frontend renders
// the feature list in this order, so it must not be sorted or extended here.
var AIFeatureIDs = []string{
	"requirement.create",
	"requirement.refine",
	"requirement.decompose",
	"assistant",
	"duplicate.detect",
	"search.semantic",
	"work_item.triage",
	"test.draft",
	"project.plan",
	"report.summary",
	"report.draft",
}

// AIFeatureState is one entry of GET /projects/{id}/ai-features.
type AIFeatureState struct {
	ID      string `json:"id"`
	Enabled bool   `json:"enabled"`
}

// ProjectAIFeatures ports projects/router.py::get_project_ai_features: every
// registered feature with its per-project switch, where a missing entry keeps
// existing projects enabled (ai/features.py::is_feature_enabled).
func (s *Store) ProjectAIFeatures(ctx context.Context, projectID string) ([]AIFeatureState, error) {
	var raw []byte
	err := s.pool.QueryRow(ctx,
		`SELECT ai_settings FROM projects WHERE id = $1::uuid`, projectID).Scan(&raw)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, &AIStatusError{Status: http.StatusNotFound, Detail: "项目不存在"}
	}
	if err != nil {
		return nil, err
	}
	settings := decodeAISettings(raw)
	features := make([]AIFeatureState, 0, len(AIFeatureIDs))
	for _, id := range AIFeatureIDs {
		features = append(features, AIFeatureState{ID: id, Enabled: settings.featureEnabled(id)})
	}
	return features, nil
}
