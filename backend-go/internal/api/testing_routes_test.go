package api

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestTestingRouteRegistration(t *testing.T) {
	s := &Server{}
	mux := http.NewServeMux()
	s.RegisterVersionRoutes(mux)
	s.RegisterReleaseRoutes(mux)
	s.RegisterTestCaseRoutes(mux)
	s.RegisterTestRunRoutes(mux)
	id := "11111111-1111-4111-8111-111111111111"
	routes := []struct{ method, path string }{
		{"GET", "versions/projects/" + id}, {"POST", "versions/projects/" + id}, {"GET", "versions/projects/" + id + "/report"}, {"GET", "versions/" + id}, {"PUT", "versions/" + id}, {"DELETE", "versions/" + id}, {"POST", "versions/" + id + "/release"}, {"GET", "versions/work-items/" + id}, {"POST", "versions/work-items/" + id}, {"DELETE", "versions/work-items/" + id + "/" + id},
		{"GET", "releases/"}, {"POST", "releases/"}, {"GET", "releases/" + id}, {"PUT", "releases/" + id}, {"DELETE", "releases/" + id}, {"GET", "releases/" + id + "/items"}, {"POST", "releases/" + id + "/items"}, {"PUT", "releases/" + id + "/items/" + id}, {"DELETE", "releases/" + id + "/items/" + id}, {"POST", "releases/" + id + "/notes/draft"},
		{"GET", "test-cases/"}, {"POST", "test-cases/"}, {"GET", "test-cases/" + id}, {"PUT", "test-cases/" + id}, {"DELETE", "test-cases/" + id}, {"GET", "test-cases/by-work-item/" + id}, {"GET", "test-cases/by-requirement/" + id}, {"POST", "test-cases/drafts/generate"}, {"GET", "test-cases/drafts"}, {"GET", "test-cases/drafts/" + id}, {"PUT", "test-cases/drafts/" + id}, {"POST", "test-cases/drafts/" + id + "/adopt"}, {"POST", "test-cases/drafts/" + id + "/reject"},
		{"GET", "test-runs/"}, {"POST", "test-runs/"}, {"GET", "test-runs/" + id}, {"PUT", "test-runs/" + id}, {"DELETE", "test-runs/" + id}, {"GET", "test-runs/by-defect/" + id}, {"GET", "test-runs/" + id + "/results"}, {"POST", "test-runs/" + id + "/results"}, {"PUT", "test-runs/" + id + "/results/" + id}, {"POST", "test-runs/" + id + "/summary"}, {"POST", "test-runs/" + id + "/summary/adopt"},
	}
	if len(routes) != 44 {
		t.Fatal(len(routes))
	}
	for _, route := range routes {
		r := httptest.NewRequest(route.method, "/api/v1/"+route.path, nil)
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, r)
		if w.Code != 401 {
			t.Errorf("%s %s status=%d body=%s", route.method, route.path, w.Code, w.Body.String())
		}
	}
}
