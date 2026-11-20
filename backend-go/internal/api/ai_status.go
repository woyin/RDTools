package api

// JR-A02: the two endpoints the frontend needs before it can show any AI
// surface. GET /ai/status answers without a database and stays reachable while
// the provider is unconfigured; GET /projects/{id}/ai-features reports the
// per-project switches and requires work_items.create, as in the reference
// service (projects/router.py:155).

import (
	"net/http"
	"net/url"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/config"
)

// RegisterAIStatusRoutes mounts the availability endpoints. server.go makes one
// call, next to RegisterAIDraftRoutes and RegisterScheduleRoutes.
func (s *Server) RegisterAIStatusRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/ai/status", s.aiStatus)
	mux.HandleFunc("GET /api/v1/projects/{projectID}/ai-features", s.projectAIFeatures)
}

type aiEmbeddingStatus struct {
	Available bool   `json:"available"`
	Mode      string `json:"mode"`
	Model     string `json:"model"`
}

type aiStatusResponse struct {
	Configured    bool              `json:"configured"`
	Provider      string            `json:"provider"`
	Model         string            `json:"model"`
	APIHost       string            `json:"api_host"`
	Embedding     aiEmbeddingStatus `json:"embedding"`
	StubResponses bool              `json:"stub_responses"`
}

// configured mirrors ai/status.py: the stub path counts as configured, keyed
// providers need an API key, and a local runtime needs an API base.
func configuredProvider(settings config.AISettings) (bool, config.AIProviderSettings) {
	provider := settings.DefaultProvider
	if provider == "" {
		provider = "openai"
	}
	providerSettings := settings.Providers[provider]
	if settings.StubResponses {
		return true, providerSettings
	}
	switch provider {
	case "openai", "anthropic", "google":
		return strings.TrimSpace(providerSettings.APIKey) != "", providerSettings
	case "local":
		return strings.TrimSpace(providerSettings.APIBase) != "", providerSettings
	}
	return false, providerSettings
}

// aiStatus answers GET /api/v1/ai/status. It never exposes key material: only
// the host name of the API base is reported.
func (s *Server) aiStatus(w http.ResponseWriter, r *http.Request) {
	provider := s.cfg.AI.DefaultProvider
	if provider == "" {
		provider = "openai"
	}
	configured, providerSettings := configuredProvider(s.cfg.AI)
	host := ""
	if trimmed := strings.TrimSpace(providerSettings.APIBase); trimmed != "" {
		if parsed, err := url.Parse(trimmed); err == nil {
			host = parsed.Host
		}
	}
	writeJSON(w, http.StatusOK, aiStatusResponse{
		Configured:    configured,
		Provider:      provider,
		Model:         strings.TrimSpace(providerSettings.Model),
		APIHost:       host,
		Embedding:     aiEmbeddingStatus{Available: false, Mode: "keyword", Model: ""},
		StubResponses: s.cfg.AI.StubResponses,
	})
}

// projectAIFeatures answers GET /api/v1/projects/{id}/ai-features.
func (s *Server) projectAIFeatures(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	projectID := r.PathValue("projectID")
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), projectID))
		return
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.store, principal(user),
		&projectID, authz.ResourceWorkItems, authz.ActionCreate); err != nil {
		s.writeAIError(w, err)
		return
	}
	features, err := s.store.ProjectAIFeatures(r.Context(), projectID)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"features": features})
}
