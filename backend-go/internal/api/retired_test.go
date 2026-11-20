package api

import (
	"github.com/woyin/RDTools/backend-go/internal/config"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestCollectionPathsDoNotRedirect(t *testing.T) {
	handler := New(config.Config{}, nil).Handler()
	for _, path := range []string{"/api/v1/teams", "/api/v1/requirements", "/api/v1/issues", "/api/v1/features", "/api/v1/work-items", "/api/v1/notification-preferences", "/api/v1/comments"} {
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, httptest.NewRequest("GET", path, nil))
		if response.Code != http.StatusUnauthorized || response.Header().Get("Location") != "" {
			t.Fatalf("%s must authenticate directly, got %d %v", path, response.Code, response.Header())
		}
	}
}
func TestRetiredRoutesPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	handler := h.Server.Handler()
	cases := []struct{ method, path string }{{"GET", "/api/v1/requirements"}, {"POST", "/api/v1/requirements/"}, {"GET", "/api/v1/requirements/any-old-id"}, {"PUT", "/api/v1/requirements/id"}, {"DELETE", "/api/v1/requirements/id"}, {"PATCH", "/api/v1/requirements/id/status"}, {"GET", "/api/v1/requirements/id/children"}, {"POST", "/api/v1/requirements/id/split"}, {"POST", "/api/v1/requirements/id/clarify"}, {"GET", "/api/v1/issues"}, {"POST", "/api/v1/issues/"}, {"GET", "/api/v1/issues/any-old-id"}, {"PUT", "/api/v1/issues/id"}, {"PATCH", "/api/v1/issues/id/status"}, {"DELETE", "/api/v1/issues/id"}, {"POST", "/api/v1/issues/id/triage"}}
	for _, tc := range cases {
		r := httptest.NewRequest(tc.method, tc.path, nil)
		r.Header.Set("Authorization", "Bearer "+h.Token)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		if w.Code != 410 {
			t.Fatalf("%s %s: %d %s", tc.method, tc.path, w.Code, w.Body.String())
		}
	}
}
