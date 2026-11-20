package api

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestFrontendHandler(t *testing.T) {
	root := t.TempDir()
	for name, body := range map[string]string{"index.html": "SPA", "app.js": "asset"} {
		if err := os.WriteFile(filepath.Join(root, name), []byte(body), 0600); err != nil {
			t.Fatal(err)
		}
	}
	backend := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(418) })
	handler := FrontendHandler(backend, root)
	for _, tc := range []struct {
		method, path string
		status       int
		body         string
	}{{"GET", "/", 200, "SPA"}, {"GET", "/projects/demo", 200, "SPA"}, {"GET", "/app.js", 200, "asset"}, {"HEAD", "/projects/demo", 200, ""}, {"GET", "/assets/missing.js", 404, ""}, {"GET", "/api/v1/missing", 418, ""}, {"GET", "/health/readiness", 418, ""}, {"GET", "/mcp", 418, ""}, {"POST", "/projects", 418, ""}} {
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, httptest.NewRequest(tc.method, tc.path, nil))
		if w.Code != tc.status || tc.body != "" && w.Body.String() != tc.body {
			t.Fatalf("%s %s: %d %s", tc.method, tc.path, w.Code, w.Body.String())
		}
	}
}
