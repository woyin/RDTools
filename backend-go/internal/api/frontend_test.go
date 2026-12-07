package api

import (
	"bytes"
	"compress/gzip"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestFrontendHandlerCompressionAndCaching(t *testing.T) {
	root := t.TempDir()
	asset := string(bytes.Repeat([]byte("console.log('rdtools');\n"), 40))
	const version = "{\"commit\":\"abc\"}"
	for name, body := range map[string]string{"assets/app-9f2c.js": asset, "index.html": "SPA", "version.json": version} {
		if err := os.MkdirAll(filepath.Dir(filepath.Join(root, name)), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(root, name), []byte(body), 0600); err != nil {
			t.Fatal(err)
		}
	}
	const immutable = "public, max-age=31536000, immutable"
	backend := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(418) })
	handler := FrontendHandler(backend, root)
	get := func(method, target, encoding string, header map[string]string) *httptest.ResponseRecorder {
		r := httptest.NewRequest(method, target, nil)
		if encoding != "" {
			r.Header.Set("Accept-Encoding", encoding)
		}
		for name, value := range header {
			r.Header.Set(name, value)
		}
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	decode := func(t *testing.T, w *httptest.ResponseRecorder) string {
		t.Helper()
		// A HEAD response carries the headers of the gzip representation without its body.
		if w.Header().Get("Content-Encoding") != "gzip" || w.Body.Len() == 0 {
			return w.Body.String()
		}
		reader, err := gzip.NewReader(w.Body)
		if err != nil {
			t.Fatal(err)
		}
		body, err := io.ReadAll(reader)
		if err != nil {
			t.Fatal(err)
		}
		return string(body)
	}
	for _, tc := range []struct {
		name, method, target, encoding, cacheControl, body string
		gzip                                               bool
	}{
		{"gzip asset", "GET", "/assets/app-9f2c.js", "gzip", immutable, asset, true},
		{"identity asset", "GET", "/assets/app-9f2c.js", "", immutable, asset, false},
		{"gzip refused", "GET", "/assets/app-9f2c.js", "br, gzip;q=0", immutable, asset, false},
		{"HEAD asset", "HEAD", "/assets/app-9f2c.js", "gzip", immutable, "", true},
		{"unhashed file", "GET", "/version.json", "gzip", "", version, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			w := get(tc.method, tc.target, tc.encoding, nil)
			if w.Code != 200 || w.Header().Get("Cache-Control") != tc.cacheControl || w.Header().Get("Vary") != "Accept-Encoding" {
				t.Fatalf("status %d, Cache-Control %q, Vary %q", w.Code, w.Header().Get("Cache-Control"), w.Header().Get("Vary"))
			}
			if (w.Header().Get("Content-Encoding") == "gzip") != tc.gzip {
				t.Fatalf("Content-Encoding %q, want gzip=%v", w.Header().Get("Content-Encoding"), tc.gzip)
			}
			if body := decode(t, w); body != tc.body {
				t.Fatalf("decoded body has %d bytes, want %d", len(body), len(tc.body))
			}
		})
	}
	for _, target := range []string{"/", "/projects/demo"} {
		if w := get("GET", target, "gzip", nil); w.Code != 200 || w.Header().Get("Cache-Control") != "no-cache" || w.Body.String() != "SPA" {
			t.Fatalf("%s: status %d, Cache-Control %q, body %q", target, w.Code, w.Header().Get("Cache-Control"), w.Body.String())
		}
	}
	first := get("GET", "/assets/app-9f2c.js", "gzip", nil)
	second := get("GET", "/assets/app-9f2c.js", "gzip", map[string]string{"If-Modified-Since": first.Header().Get("Last-Modified")})
	if second.Code != http.StatusNotModified || second.Body.Len() != 0 || second.Header().Get("Cache-Control") != immutable {
		t.Fatalf("revalidation: status %d, body %d bytes, Cache-Control %q", second.Code, second.Body.Len(), second.Header().Get("Cache-Control"))
	}
}

func TestAcceptsGzip(t *testing.T) {
	for header, want := range map[string]bool{
		"": false, "gzip": true, "br, gzip": true, "GZIP": true, "*": true, "gzip;q=0": false,
		"*;q=0, gzip": true, "gzip;q=0.5": true, "br": false, "identity": false,
	} {
		if got := acceptsGzip(header); got != want {
			t.Errorf("acceptsGzip(%q) = %v, want %v", header, got, want)
		}
	}
}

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
