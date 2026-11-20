package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
)

func TestOpenAPIRoutes(t *testing.T) {
	s := New(config.Config{}, nil)
	mux := http.NewServeMux()
	mux.Handle("/", s.Handler())
	s.RegisterOpenAPIRoutes(mux)
	checkOpenAPIResponses(t, mux)
}

func TestOpenAPIWithFrontend(t *testing.T) {
	s := New(config.Config{}, nil)
	apiHandler := s.Handler()
	probe := httptest.NewRecorder()
	apiHandler.ServeHTTP(probe, httptest.NewRequest(http.MethodGet, "/openapi.json", nil))
	if probe.Code != http.StatusOK {
		t.Fatalf("Server.Handler OpenAPI status = %d, want 200", probe.Code)
	}
	root := t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "index.html"), []byte("SPA fallback"), 0600); err != nil {
		t.Fatal(err)
	}
	checkOpenAPIResponses(t, FrontendHandler(apiHandler, root))
}

func checkOpenAPIResponses(t *testing.T, handler http.Handler) {
	t.Helper()
	for _, route := range []struct {
		path        string
		contentType string
		marker      string
	}{
		{"/openapi.json", "application/json; charset=utf-8", ""},
		{"/docs", "text/html; charset=utf-8", "url: '/openapi.json'"},
		{"/docs/oauth2-redirect", "text/html; charset=utf-8", "swaggerUIRedirectOauth2"},
		{"/redoc", "text/html; charset=utf-8", `spec-url="/openapi.json"`},
	} {
		for _, method := range []string{http.MethodGet, http.MethodHead} {
			t.Run(method+" "+route.path, func(t *testing.T) {
				rec := httptest.NewRecorder()
				handler.ServeHTTP(rec, httptest.NewRequest(method, route.path, nil))
				if rec.Code != http.StatusOK || rec.Header().Get("Content-Type") != route.contentType {
					t.Fatalf("got status %d and Content-Type %q, want 200 and %q", rec.Code, rec.Header().Get("Content-Type"), route.contentType)
				}
				if method == http.MethodHead {
					if rec.Body.Len() != 0 {
						t.Error("HEAD returned a body")
					}
					return
				}
				if route.marker != "" {
					if !strings.Contains(rec.Body.String(), route.marker) {
						t.Errorf("HTML response is missing %q", route.marker)
					}
					return
				}
				var spec struct {
					OpenAPI string                     `json:"openapi"`
					Paths   map[string]json.RawMessage `json:"paths"`
				}
				if err := json.Unmarshal(rec.Body.Bytes(), &spec); err != nil {
					t.Fatalf("decode OpenAPI document: %v", err)
				}
				if !strings.HasPrefix(spec.OpenAPI, "3.") || len(spec.Paths) == 0 {
					t.Errorf("OpenAPI version %q, paths %d", spec.OpenAPI, len(spec.Paths))
				}
			})
		}
	}
}
