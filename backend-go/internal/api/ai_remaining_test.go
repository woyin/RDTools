package api

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
)

func TestAIRemainingRetirement(t *testing.T) {
	for _, tc := range []struct {
		name, route, body string
		configured        bool
		status            int
	}{
		{"unconfigured", "clarify", "ai_not_configured", false, http.StatusServiceUnavailable},
		{"refinement", "clarify", "refinement-drafts", true, http.StatusGone},
		{"report", "weekly-report", "周报草稿", true, http.StatusGone},
		{"assignment requires login", "suggest-assignment", "detail", true, http.StatusUnauthorized},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := New(config.Config{AI: config.AISettings{StubResponses: tc.configured}}, nil)
			mux := http.NewServeMux()
			s.RegisterAIDraftRoutes(mux)
			s.RegisterAIStatusRoutes(mux)
			s.RegisterScheduleRoutes(mux)
			s.RegisterAIRemainingRoutes(mux)
			w := httptest.NewRecorder()
			mux.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/v1/ai/"+tc.route, nil))
			if w.Code != tc.status || !strings.Contains(w.Body.String(), tc.body) {
				t.Fatalf("status %d, body %s", w.Code, w.Body.String())
			}
		})
	}
}
