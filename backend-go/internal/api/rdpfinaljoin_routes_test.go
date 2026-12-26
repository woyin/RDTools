package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
)

// TestRDPFinalJoinSCIMGroupMappingRoutesMounted proves the shared server
// registration exposes the administrator SCIM group mapping surface and that
// the SCIM Groups POST/DELETE handlers are wired to their real behaviour (403
// for an unscoped token, 404 for a malformed group id) instead of the old 501.
func TestRDPFinalJoinSCIMGroupMappingRoutesMounted(t *testing.T) {
	cfg := config.Config{}
	cfg.SCIM.Enabled = true
	cfg.SCIM.Token = strings.Repeat("b", 40)
	handler := New(cfg, nil).Handler()

	const mappingID = "11111111-1111-4111-8111-111111111111"
	adminCases := []struct{ method, path string }{
		{http.MethodGet, "/api/v1/enterprise/scim/group-mappings"},
		{http.MethodPost, "/api/v1/enterprise/scim/group-mappings"},
		{http.MethodDelete, "/api/v1/enterprise/scim/group-mappings/" + mappingID},
	}
	for _, tc := range adminCases {
		rec := httptest.NewRecorder()
		req := httptest.NewRequest(tc.method, tc.path, strings.NewReader("{}"))
		req.Header.Set("Content-Type", "application/json")
		handler.ServeHTTP(rec, req)
		if rec.Code != http.StatusUnauthorized {
			t.Fatalf("%s %s = %d, want 401 (body %s)", tc.method, tc.path, rec.Code, rec.Body.String())
		}
	}

	// SCIM service token, no organization scope: creation must be refused with
	// 403 rather than reaching the old 501 stub.
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/api/v1/scim/v2/Groups", strings.NewReader(`{"externalId":"eng","displayName":"Engineering"}`))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+cfg.SCIM.Token)
	handler.ServeHTTP(rec, req)
	if rec.Code != http.StatusForbidden {
		t.Fatalf("unscoped SCIM group create = %d, want 403 (body %s)", rec.Code, rec.Body.String())
	}

	rec = httptest.NewRecorder()
	req = httptest.NewRequest(http.MethodDelete, "/api/v1/scim/v2/Groups/not-a-uuid", nil)
	req.Header.Set("Authorization", "Bearer "+cfg.SCIM.Token)
	handler.ServeHTTP(rec, req)
	if rec.Code != http.StatusNotFound {
		t.Fatalf("malformed SCIM group delete = %d, want 404 (body %s)", rec.Code, rec.Body.String())
	}
}

// TestRDPFinalJoinOpenAPIContract pins the shared contract to the integrated
// surfaces: group mapping paths exist and SCIM Groups no longer documents 501.
func TestRDPFinalJoinOpenAPIContract(t *testing.T) {
	var spec struct {
		Paths map[string]map[string]json.RawMessage `json:"paths"`
	}
	if err := json.Unmarshal([]byte(openAPISpec), &spec); err != nil {
		t.Fatalf("decode embedded OpenAPI: %v", err)
	}
	for _, path := range []string{
		"/api/v1/enterprise/scim/group-mappings",
		"/api/v1/enterprise/scim/group-mappings/{mapping_id}",
		"/api/v1/enterprise/organizations/backfill",
		"/api/v1/auth/oauth/rebind/preview",
		"/api/v1/auth/oauth/rebind/confirmations",
	} {
		if _, ok := spec.Paths[path]; !ok {
			t.Fatalf("OpenAPI missing path %s", path)
		}
	}
	mapping := spec.Paths["/api/v1/enterprise/scim/group-mappings"]
	for _, method := range []string{"get", "post"} {
		if _, ok := mapping[method]; !ok {
			t.Fatalf("OpenAPI group-mappings missing %s", method)
		}
	}
	if _, ok := spec.Paths["/api/v1/enterprise/scim/group-mappings/{mapping_id}"]["delete"]; !ok {
		t.Fatal("OpenAPI group-mappings/{mapping_id} missing delete")
	}
	for _, method := range []string{"post", "delete"} {
		raw := spec.Paths["/api/v1/scim/v2/Groups"][method]
		if method == "delete" {
			raw = spec.Paths["/api/v1/scim/v2/Groups/{group_id}"][method]
		}
		if strings.Contains(string(raw), "501") || strings.Contains(string(raw), "未启用：") {
			t.Fatalf("SCIM Groups %s still documents the 501 stub: %s", method, raw)
		}
	}
	if strings.Contains(openAPISpec, "在 OIDC 回调携带 rebind_code") {
		t.Fatal("OpenAPI still describes rebind_code as a query parameter")
	}
}
