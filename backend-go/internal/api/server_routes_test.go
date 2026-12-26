package api

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
)

// TestHandlerRegistersWholeMux registers every route group at once. The
// per-group tests build their own mux, so they cannot catch a ServeMux panic:
// Go 1.22 panics when two patterns overlap and neither is more specific, which
// is how the schedule read route and the velocity route broke cmd/server while
// every unit test stayed green.
func TestHandlerRegistersWholeMux(t *testing.T) {
	defer func() {
		if recovered := recover(); recovered != nil {
			t.Fatalf("Handler() panics while registering routes: %v", recovered)
		}
	}()
	if handler := New(config.Config{}, nil).Handler(); handler == nil {
		t.Fatal("Handler() returned nil")
	}
}

// TestHandlerDispatchesSprintRoutes sends requests through the real mux and
// checks which handler answered. An unauthenticated request answers 401 from
// that route's own handler, so 401 proves the path reached its own route, while
// the schedule subtree answers 404 for tails it does not own.
func TestHandlerDispatchesSprintRoutes(t *testing.T) {
	handler := New(config.Config{}, nil).Handler()
	sprintID := "11111111-1111-4111-8111-111111111111"
	suggestionID := "22222222-2222-4222-8222-222222222222"
	cases := []struct {
		name   string
		target string
		want   int
	}{
		{"velocity keeps its literal route", "/api/v1/sprints/projects/" + sprintID + "/velocity", http.StatusUnauthorized},
		{"sprint detail", "/api/v1/sprints/" + sprintID, http.StatusUnauthorized},
		{"sprint items", "/api/v1/sprints/" + sprintID + "/items", http.StatusUnauthorized},
		{"sprint board", "/api/v1/sprints/" + sprintID + "/board", http.StatusUnauthorized},
		{"schedule suggestion read", "/api/v1/sprints/" + sprintID + "/schedule-suggestions/" + suggestionID, http.StatusUnauthorized},
		{"schedule feedback read keeps its literal route", "/api/v1/sprints/" + sprintID + "/schedule-suggestions/" + suggestionID + "/feedback", http.StatusUnauthorized},
		{"unknown tail is not found", "/api/v1/sprints/" + sprintID + "/not-a-route", http.StatusNotFound},
		{"schedule subtree rejects extra segments", "/api/v1/sprints/" + sprintID + "/schedule-suggestions/" + suggestionID + "/apply", http.StatusNotFound},
	}
	for _, testCase := range cases {
		t.Run(testCase.name, func(t *testing.T) {
			recorder := httptest.NewRecorder()
			handler.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, testCase.target, nil))
			if recorder.Code != testCase.want {
				t.Fatalf("GET %s = %d, want %d (body %q)",
					testCase.target, recorder.Code, testCase.want, recorder.Body.String())
			}
		})
	}
}

// TestHandlerDispatchesWave2RouteGroups proves the seven wave-2 registration
// calls are wired into the real mux (Q1) and reach their own handlers without
// a ServeMux pattern conflict. Unauthenticated requests answer 401 from the
// route's own auth guard; SCIM answers 404 because the zero Config keeps SCIM
// disabled, which is the documented fail-closed behavior.
func TestHandlerDispatchesWave2RouteGroups(t *testing.T) {
	handler := New(config.Config{}, nil).Handler()
	id := "11111111-1111-4111-8111-111111111111"
	cases := []struct {
		name   string
		method string
		target string
		want   int
	}{
		{"process templates list", http.MethodGet, "/api/v1/process-templates", http.StatusUnauthorized},
		{"process templates item", http.MethodGet, "/api/v1/process-templates/" + id, http.StatusUnauthorized},
		{"team norms", http.MethodGet, "/api/v1/teams/" + id + "/norms", http.StatusUnauthorized},
		{"scim users disabled", http.MethodGet, "/api/v1/scim/v2/Users", http.StatusNotFound},
		{"scim config disabled", http.MethodGet, "/api/v1/scim/v2/ServiceProviderConfig", http.StatusNotFound},
		{"organizations list", http.MethodGet, "/api/v1/enterprise/organizations", http.StatusUnauthorized},
		{"organization isolation", http.MethodPut, "/api/v1/enterprise/organizations/" + id + "/isolation", http.StatusUnauthorized},
		{"ai finops report", http.MethodGet, "/api/v1/enterprise/projects/" + id + "/ai-finops", http.StatusUnauthorized},
		{"ai finops rate", http.MethodPut, "/api/v1/enterprise/projects/" + id + "/ai-finops/rate", http.StatusUnauthorized},
		{"ai effort inputs list", http.MethodGet, "/api/v1/projects/" + id + "/ai-effort-inputs", http.StatusUnauthorized},
		{"ai effort input item", http.MethodPut, "/api/v1/ai-effort-inputs/" + id, http.StatusUnauthorized},
		{"agent runs list", http.MethodGet, "/api/v1/agent-runs", http.StatusUnauthorized},
		{"agent run trace", http.MethodGet, "/api/v1/agent-runs/" + id + "/trace", http.StatusUnauthorized},
		{"agent run events", http.MethodGet, "/api/v1/agent-runs/" + id + "/events", http.StatusUnauthorized},
		{"admin system health", http.MethodGet, "/api/v1/admin/system-health", http.StatusUnauthorized},
		{"unknown agent-runs tail", http.MethodGet, "/api/v1/agent-runs/" + id + "/nope", http.StatusNotFound},
	}
	for _, testCase := range cases {
		t.Run(testCase.name, func(t *testing.T) {
			recorder := httptest.NewRecorder()
			handler.ServeHTTP(recorder, httptest.NewRequest(testCase.method, testCase.target, nil))
			if recorder.Code != testCase.want {
				t.Fatalf("%s %s = %d, want %d (body %q)",
					testCase.method, testCase.target, recorder.Code, testCase.want, recorder.Body.String())
			}
		})
	}
}
