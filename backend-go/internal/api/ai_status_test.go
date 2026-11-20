package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/security"
)

// TestAIStatusEndpointReportsConfiguration proves GET /api/v1/ai/status answers
// without a database and never echoes key material. The frontend calls it to
// decide whether AI panels are usable, so it must stay reachable while the
// provider is unconfigured.
func TestAIStatusEndpointReportsConfiguration(t *testing.T) {
	cfg := config.Config{
		Environment: "test",
		AI: config.AISettings{
			DefaultProvider: "openai",
			Providers: map[string]config.AIProviderSettings{
				"openai": {APIKey: "sk-secret-value", Model: "gpt-4o-mini", APIBase: "https://api.example.test/v1"},
			},
			DraftTimeoutSeconds: 60,
		},
	}
	mux := http.NewServeMux()
	New(cfg, nil).RegisterAIStatusRoutes(mux)
	recorder := httptest.NewRecorder()
	mux.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/api/v1/ai/status", nil))
	if recorder.Code != http.StatusOK {
		t.Fatalf("status code = %d, want 200 (body %s)", recorder.Code, recorder.Body.String())
	}
	if strings.Contains(recorder.Body.String(), "sk-secret-value") {
		t.Fatalf("status leaked the API key: %s", recorder.Body.String())
	}
	var body struct {
		Configured    bool   `json:"configured"`
		Provider      string `json:"provider"`
		Model         string `json:"model"`
		APIHost       string `json:"api_host"`
		StubResponses bool   `json:"stub_responses"`
		Embedding     struct {
			Available bool   `json:"available"`
			Mode      string `json:"mode"`
			Model     string `json:"model"`
		} `json:"embedding"`
	}
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
		t.Fatalf("decode body: %v", err)
	}
	if !body.Configured || body.Provider != "openai" || body.Model != "gpt-4o-mini" {
		t.Fatalf("unexpected status: %+v", body)
	}
	if body.APIHost != "api.example.test" {
		t.Fatalf("api_host = %q, want api.example.test", body.APIHost)
	}
	if body.StubResponses {
		t.Fatal("stub_responses must be false for a real configuration")
	}
	if body.Embedding.Mode != "keyword" || body.Embedding.Available {
		t.Fatalf("embedding = %+v, want keyword/unavailable (Go has no embedding surface)", body.Embedding)
	}
}

// TestAIStatusEndpointCountsStubAsConfigured mirrors ai/status.py: the stub path
// is reported as configured so non-production UIs keep working.
func TestAIStatusEndpointCountsStubAsConfigured(t *testing.T) {
	cfg := config.Config{
		Environment: "test",
		AI:          config.AISettings{DefaultProvider: "openai", StubResponses: true},
	}
	mux := http.NewServeMux()
	New(cfg, nil).RegisterAIStatusRoutes(mux)
	recorder := httptest.NewRecorder()
	mux.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/api/v1/ai/status", nil))
	if recorder.Code != http.StatusOK {
		t.Fatalf("status code = %d, want 200", recorder.Code)
	}
	if !strings.Contains(recorder.Body.String(), `"configured":true`) ||
		!strings.Contains(recorder.Body.String(), `"stub_responses":true`) {
		t.Fatalf("stub configuration not reported: %s", recorder.Body.String())
	}
}

// TestProjectAIFeaturesNeedsCreatePermission proves the feature list requires
// work_items.create and reports every registered feature, defaulting to enabled.
func TestProjectAIFeaturesNeedsCreatePermission(t *testing.T) {
	settings := openAISettings("", "", "")
	harness := newAIHarness(t, settings)
	ctx := context.Background()
	mux := http.NewServeMux()
	harness.Server.RegisterAIStatusRoutes(mux)

	call := func(token string) *httptest.ResponseRecorder {
		recorder := httptest.NewRecorder()
		mux.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet,
			"/api/v1/projects/"+harness.ProjectID+"/ai-features?token="+token, nil))
		return recorder
	}

	owner := call(harness.Token)
	if owner.Code != http.StatusOK {
		t.Fatalf("owner call = %d, want 200 (body %s)", owner.Code, owner.Body.String())
	}
	var body struct {
		Features []struct {
			ID      string `json:"id"`
			Enabled bool   `json:"enabled"`
		} `json:"features"`
	}
	if err := json.Unmarshal(owner.Body.Bytes(), &body); err != nil {
		t.Fatalf("decode features: %v", err)
	}
	if len(body.Features) != 11 {
		t.Fatalf("feature count = %d, want 11 (ai/features.py AI_FEATURES)", len(body.Features))
	}
	if body.Features[0].ID != "requirement.create" || !body.Features[0].Enabled {
		t.Fatalf("first feature = %+v, want requirement.create enabled by default", body.Features[0])
	}

	var viewerID string
	if err := harness.Pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role)
		VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"aid-viewer-"+harnessSuffix(t), "aid-viewer-"+harnessSuffix(t)+"@example.test").Scan(&viewerID); err != nil {
		t.Fatalf("seed viewer: %v", err)
	}
	if _, err := harness.Pool.Exec(ctx, `INSERT INTO project_members (id, project_id, user_id, role)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'viewer')`, harness.ProjectID, viewerID); err != nil {
		t.Fatalf("seed viewer membership: %v", err)
	}
	viewerToken, err := security.IssueToken("ai-draft-test-secret", viewerID, 0, 60)
	if err != nil {
		t.Fatalf("issue viewer token: %v", err)
	}
	viewer := call(viewerToken)
	if viewer.Code != http.StatusForbidden {
		t.Fatalf("viewer call = %d, want 403 (body %s)", viewer.Code, viewer.Body.String())
	}
}
