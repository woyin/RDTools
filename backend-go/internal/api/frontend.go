package api

import (
	"net/http"
	"os"
	"path"
	"path/filepath"
	"strings"
)

// FrontendHandler serves the built SPA while preserving API and health errors.
// A missing asset stays 404; only extensionless HTML navigation uses index.html.
func FrontendHandler(api http.Handler, root string) http.Handler {
	files := http.FileServer(http.Dir(root))
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/openapi.json" || r.URL.Path == "/docs" || r.URL.Path == "/docs/oauth2-redirect" || r.URL.Path == "/redoc" || r.URL.Path == "/metrics" || strings.HasPrefix(r.URL.Path, "/api/") || strings.HasPrefix(r.URL.Path, "/health") || r.URL.Path == "/version" || strings.HasPrefix(r.URL.Path, "/mcp") || strings.HasPrefix(r.URL.Path, "/sse") || strings.HasPrefix(r.URL.Path, "/messages") {
			api.ServeHTTP(w, r)
			return
		}
		if r.Method != "GET" && r.Method != "HEAD" {
			api.ServeHTTP(w, r)
			return
		}
		clean := path.Clean("/" + r.URL.Path)
		target := filepath.Join(root, filepath.FromSlash(strings.TrimPrefix(clean, "/")))
		info, err := os.Stat(target)
		if err == nil && !info.IsDir() {
			files.ServeHTTP(w, r)
			return
		}
		if path.Ext(clean) != "" || strings.HasPrefix(clean, "/assets/") {
			http.NotFound(w, r)
			return
		}
		if _, err := os.Stat(filepath.Join(root, "index.html")); err != nil {
			http.NotFound(w, r)
			return
		}
		http.ServeFile(w, r, filepath.Join(root, "index.html"))
	})
}
