package ai

import "testing"

func TestModelRouter(t *testing.T) {
	routes := DefaultModelRoutes("openai", "gpt-4o")
	if len(routes) != 4 {
		t.Fatalf("expected 4 routes, got %d", len(routes))
	}
	got := ResolveModelRoute(routes, "deep_code_review")
	if got.Tier != "reasoning" || got.MaxTokens != 8192 {
		t.Fatalf("unexpected route: %+v", got)
	}
}
