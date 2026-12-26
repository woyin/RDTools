package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
)

// TestRDPJoinIntegrationRoutesMounted proves the shared server registration
// exposes the integrated P06/P07/SCIM group routes and the AI status pricing
// fields through the real Handler, not just a per-file test mux.
func TestRDPJoinIntegrationRoutesMounted(t *testing.T) {
	cfg := config.Config{}
	cfg.SCIM.Enabled = true
	cfg.SCIM.Token = strings.Repeat("a", 40)
	handler := New(cfg, nil).Handler()
	cases := []struct {
		method, path string
	}{
		{http.MethodPost, "/api/v1/enterprise/organizations/backfill"},
		{http.MethodPost, "/api/v1/auth/oauth/rebind/preview"},
		{http.MethodPost, "/api/v1/auth/oauth/rebind/confirmations"},
		{http.MethodGet, "/api/v1/scim/v2/Groups"},
		{http.MethodPost, "/api/v1/scim/v2/Groups"},
		{http.MethodGet, "/api/v1/scim/v2/Groups/11111111-1111-4111-8111-111111111111"},
		{http.MethodPatch, "/api/v1/scim/v2/Groups/11111111-1111-4111-8111-111111111111"},
		{http.MethodDelete, "/api/v1/scim/v2/Groups/11111111-1111-4111-8111-111111111111"},
	}
	for _, tc := range cases {
		rec := httptest.NewRecorder()
		req := httptest.NewRequest(tc.method, tc.path, strings.NewReader("{}"))
		req.Header.Set("Content-Type", "application/json")
		handler.ServeHTTP(rec, req)
		if rec.Code != http.StatusUnauthorized {
			t.Fatalf("%s %s = %d, want 401 (body %s)", tc.method, tc.path, rec.Code, rec.Body.String())
		}
	}
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/v1/ai/status", nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("ai status = %d: %s", rec.Code, rec.Body.String())
	}
	var body map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil {
		t.Fatal(err)
	}
	for _, key := range []string{"pricing_known", "pricing_source", "budget_policy"} {
		if _, ok := body[key]; !ok {
			t.Fatalf("ai status missing %q: %s", key, rec.Body.String())
		}
	}
}
