package api

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestProjectCRUDSchemas(t *testing.T) {
	for _, tc := range []struct {
		kind, body    string
		create, valid bool
	}{
		{"project", `{"name":"X"}`, true, true}, {"project", `{"name":"X","working_days":[4,0],"block_on_dependencies":"yes"}`, true, true},
		{"project", `{"name":"X","working_days":[]}`, true, false}, {"project", `{"name":"X","working_days":[1,1]}`, true, false}, {"project", `{"name":"X","working_days":[7]}`, true, false},
		{"project", `{"name":"X","status":"bad"}`, true, false}, {"project", `{"name":null}`, true, false}, {"project", `{}`, true, false},
		{"project", `{"key":null,"status":null,"working_days":null}`, false, true}, {"project", `[]`, true, false},
		{"milestone", `{"name":"M","due_date":"2026-01-01T12:00:00","status":"in_progress"}`, true, true},
		{"milestone", `{"status":"completed","completed_at":null}`, false, true}, {"milestone", `{"name":"M","due_date":"bad"}`, true, false},
		{"team", `{"team_id":"01234567-89ab-cdef-0123-456789abcdef"}`, true, true}, {"team", `{"team_id":"bad"}`, true, false}, {"team", `{"team_id":"01234567-89ab-cdef-0123-456789abcdef","role":"lead"}`, true, false},
	} {
		t.Run(tc.kind+tc.body, func(t *testing.T) {
			w := httptest.NewRecorder()
			_, ok := decodeProjectCRUDBody(w, httptest.NewRequest("POST", "/", strings.NewReader(tc.body)), tc.kind, tc.create)
			if ok != tc.valid {
				t.Fatalf("valid=%v want %v: %s", ok, tc.valid, w.Body.String())
			}
			if !ok && (w.Code != 422 || strings.Contains(w.Body.String(), `"input"`)) {
				t.Fatal(w.Body.String())
			}
		})
	}
}
func TestProjectCRUDAISettingsSchema(t *testing.T) {
	for _, tc := range []struct {
		body  string
		valid bool
	}{
		{`{}`, true}, {`{"enabled_features":{"assistant":"false"},"monthly_token_budget":1}`, true}, {`{"monthly_budget_usd":"999999.123456"}`, true},
		{`{"monthly_token_budget":0}`, false}, {`{"monthly_token_budget":2000000001}`, false}, {`{"monthly_budget_usd":"0"}`, false}, {`{"monthly_budget_usd":"0.0000001"}`, false}, {`{"monthly_budget_usd":"1000000"}`, false}, {`{"monthly_budget_usd":"NaN"}`, false}, {`{"monthly_token_budget":2,"monthly_budget_usd":"1"}`, false}, {`{"enabled_features":null}`, false},
	} {
		t.Run(tc.body, func(t *testing.T) {
			w := httptest.NewRecorder()
			_, ok := decodeProjectCRUDAISettings(w, httptest.NewRequest("PUT", "/", strings.NewReader(tc.body)))
			if ok != tc.valid {
				t.Fatalf("valid=%v want %v: %s", ok, tc.valid, w.Body.String())
			}
		})
	}
}
func TestProjectCRUDDecimalCanonical(t *testing.T) {
	for _, tc := range []struct{ input, want string }{
		{`".5"`, "0.5"}, {`"001.2000"`, "1.2000"}, {`"1e2"`, "1E+2"}, {`1.2000`, "1.2"}, {`1e2`, "100.0"},
	} {
		w := httptest.NewRecorder()
		out, ok := decodeProjectCRUDAISettings(w, httptest.NewRequest("PUT", "/", strings.NewReader(`{"monthly_budget_usd":`+tc.input+`}`)))
		if !ok || out["monthly_budget_usd"] != tc.want {
			t.Fatalf("decimal %s: %v %s", tc.input, out, w.Body.String())
		}
	}
	w := httptest.NewRecorder()
	if _, ok := decodeProjectCRUDAISettings(w, httptest.NewRequest("PUT", "/", strings.NewReader(`{"monthly_budget_usd":"1/2"}`))); ok {
		t.Fatal("fraction accepted as decimal")
	}
}

func TestProjectCRUDRouteOwnership(t *testing.T) {
	s := &Server{}
	mux := http.NewServeMux()
	s.RegisterProjectCRUDRoutes(mux)
	s.RegisterAIStatusRoutes(mux)
	paths := []struct{ method, path string }{{"GET", "/"}, {"POST", "/"}, {"GET", "/id"}, {"PUT", "/id"}, {"DELETE", "/id"}, {"GET", "/id/ai-settings"}, {"PUT", "/id/ai-settings"}, {"GET", "/id/workload"}, {"GET", "/id/timeline"}, {"GET", "/id/milestones"}, {"POST", "/id/milestones"}, {"PUT", "/id/milestones/ms"}, {"DELETE", "/id/milestones/ms"}, {"GET", "/id/teams"}, {"POST", "/id/teams"}, {"DELETE", "/id/teams/team"}, {"GET", "/id/overview"}, {"GET", "/id/repositories"}, {"GET", "/id/coding-agent-runs"}, {"GET", "/id/approvals"}}
	if len(paths) != 20 {
		t.Fatal("project CRUD implemented route count changed")
	}
	for _, tc := range paths {
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, httptest.NewRequest(tc.method, "/api/v1/projects"+tc.path, nil))
		if w.Code != 401 {
			t.Fatalf("%s %s=%d", tc.method, tc.path, w.Code)
		}
	}
	// Explicitly keep the unported external execution operation unregistered.
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, httptest.NewRequest("POST", "/api/v1/projects/id/coding-agent-runs", nil))
	if w.Code != 405 {
		t.Fatalf("unexpected coding launch handler: %d", w.Code)
	}
}
