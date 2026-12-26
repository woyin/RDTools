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

	"github.com/woyin/RDTools/backend-go/internal/ai"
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
	// PricingKnown reports whether the configured model has an explicit or
	// catalog price. Unknown pricing is never treated as zero cost.
	PricingKnown  bool           `json:"pricing_known"`
	PricingSource string         `json:"pricing_source"`
	BudgetPolicy  aiBudgetPolicy `json:"budget_policy"`
}

// aiBudgetPolicy tells operators which project budget shapes can actually be
// enforced for the current model.
type aiBudgetPolicy struct {
	USDBudgetRequiresKnownPricing bool   `json:"usd_budget_requires_known_pricing"`
	TokenBudgetAvailable          bool   `json:"token_budget_available"`
	Hint                          string `json:"hint"`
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
	model := strings.TrimSpace(providerSettings.Model)
	// Apply the configured explicit price mapping before reporting, so status
	// reflects the same prices the provider client and budget planner use.
	ai.ApplyPricingSettings(s.cfg.AI)
	pricingKnown, pricingSource := ai.PricingKnown(model)
	hint := "当前模型价格未知：仅设置 monthly_budget_usd 的请求会以 429 ai_budget_requires_known_pricing 拒绝，未知费用不按 0 计；请改用 monthly_token_budget，或通过 RDTOOLS_AI__PRICING 配置显式单价（USD/百万 token）。"
	if pricingKnown {
		hint = "当前模型价格已知（" + pricingSource + "）：USD 与 token 预算均可执行；若历史用量存在未定价记录，仅设置 monthly_budget_usd 仍会返回 429 ai_budget_requires_known_pricing。"
	}
	writeJSON(w, http.StatusOK, aiStatusResponse{
		Configured:    configured,
		Provider:      provider,
		Model:         model,
		APIHost:       host,
		Embedding:     aiEmbeddingStatus{Available: false, Mode: "keyword", Model: ""},
		StubResponses: s.cfg.AI.StubResponses,
		PricingKnown:  pricingKnown,
		PricingSource: pricingSource,
		BudgetPolicy: aiBudgetPolicy{
			USDBudgetRequiresKnownPricing: !pricingKnown,
			TokenBudgetAvailable:          true,
			Hint:                          hint,
		},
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
	if err := s.store.EnsureProjectOrgAccess(r.Context(), principal(user), projectID); err != nil {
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
