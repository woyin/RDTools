package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
)

func statusBody(t *testing.T, settings config.AISettings) map[string]any {
	t.Helper()
	cfg := config.Config{Environment: "test", AI: settings}
	mux := http.NewServeMux()
	New(cfg, nil).RegisterAIStatusRoutes(mux)
	recorder := httptest.NewRecorder()
	mux.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/api/v1/ai/status", nil))
	if recorder.Code != http.StatusOK {
		t.Fatalf("status code = %d, want 200", recorder.Code)
	}
	var body map[string]any
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
		t.Fatalf("decode body: %v", err)
	}
	return body
}

// TestAIStatusReportsUnknownPricing proves an unpriced configured model reports
// pricing_known=false and a budget hint that never treats unknown cost as zero.
func TestAIStatusReportsUnknownPricing(t *testing.T) {
	settings := config.AISettings{
		DefaultProvider: "openai",
		Providers: map[string]config.AIProviderSettings{
			"openai": {APIKey: "sk-secret-value", Model: "cpa-unknown-model", APIBase: "https://cpa.example/v1"},
		},
	}
	body := statusBody(t, settings)
	if body["pricing_known"] != false {
		t.Fatalf("pricing_known = %v, want false", body["pricing_known"])
	}
	if body["pricing_source"] != "" {
		t.Fatalf("pricing_source = %v, want empty", body["pricing_source"])
	}
	policy, ok := body["budget_policy"].(map[string]any)
	if !ok || policy["usd_budget_requires_known_pricing"] != true || policy["token_budget_available"] != true {
		t.Fatalf("unexpected budget_policy: %v", body["budget_policy"])
	}
	if hint, _ := policy["hint"].(string); !strings.Contains(hint, "ai_budget_requires_known_pricing") {
		t.Fatalf("hint must name the rejection code, got %q", hint)
	}
}

// TestAIStatusReportsExplicitPricing proves a configured explicit price makes
// pricing_known=true with source "configured", while the response never leaks
// key material.
func TestAIStatusReportsExplicitPricing(t *testing.T) {
	settings := config.AISettings{
		DefaultProvider: "openai",
		Providers: map[string]config.AIProviderSettings{
			"openai": {APIKey: "sk-secret-value", Model: "cpa-model", APIBase: "https://cpa.example/v1"},
		},
		Pricing: []config.AIPricingRule{{Model: "cpa-model", InputPerM: 0.5, OutputPerM: 1.5}},
	}
	body := statusBody(t, settings)
	if body["pricing_known"] != true || body["pricing_source"] != "configured" {
		t.Fatalf("pricing_known=%v source=%v, want true/configured", body["pricing_known"], body["pricing_source"])
	}
	policy, _ := body["budget_policy"].(map[string]any)
	if policy == nil || policy["usd_budget_requires_known_pricing"] != false {
		t.Fatalf("unexpected budget_policy: %v", body["budget_policy"])
	}
	encoded, _ := json.Marshal(body)
	if strings.Contains(string(encoded), "sk-secret-value") {
		t.Fatal("status leaked key material")
	}
}
