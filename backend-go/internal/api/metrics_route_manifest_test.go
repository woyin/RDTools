package api

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// TestMetricsDomainRouteManifest is the complete Python router method/path inventory.
func TestMetricsDomainRouteManifest(t *testing.T) {
	s := &Server{}
	mux := http.NewServeMux()
	s.RegisterWorkspaceRoutes(mux)
	s.RegisterInsightsRoutes(mux)
	s.RegisterAnalyticsRoutes(mux)
	s.RegisterDashboardRoutes(mux)
	s.RegisterMetricsRoutes(mux)
	s.RegisterReportsRoutes(mux)
	s.RegisterDefectAnalysisRoutes(mux)
	routes := []struct{ method, path string }{{"GET", "/workspace/summary"}, {"GET", "/insights/delivery"}, {"GET", "/analytics/projects/{id}/overview"}, {"POST", "/analytics/projects/{id}/ai-insights"}, {"GET", "/reports/projects/{id}/management"}, {"GET", "/reports/projects/{id}/management.csv"}, {"POST", "/reports/export/pdf"}, {"POST", "/reports/export/excel"}, {"GET", "/dashboards/"}, {"POST", "/dashboards/"}, {"GET", "/dashboards/{id}"}, {"PUT", "/dashboards/{id}"}, {"DELETE", "/dashboards/{id}"}, {"GET", "/dashboards/{id}/widgets"}, {"POST", "/dashboards/{id}/widgets"}, {"PUT", "/dashboards/{id}/widgets/{id}"}, {"DELETE", "/dashboards/{id}/widgets/{id}"}, {"GET", "/dashboards/{id}/widgets/{id}/data"}, {"POST", "/defect-analysis/root-cause-drafts"}, {"POST", "/defect-analysis/root-cause-drafts/{id}/adopt"}}
	for _, kind := range []string{"defect-metrics", "defect-trend", "defect-distribution"} {
		routes = append(routes, struct{ method, path string }{"GET", "/defect-analysis/projects/{id}/" + kind})
	}
	for _, kind := range []string{"cycle-time", "lead-time", "throughput", "wip", "bottlenecks", "dora", "velocity-trend", "quality-trends", "anomalies", "delivery-prediction", "dashboard", "git-metrics", "cicd-metrics", "ai-efficiency"} {
		routes = append(routes, struct{ method, path string }{"GET", "/metrics/projects/{id}/" + kind})
	}
	routes = append(routes, struct{ method, path string }{"POST", "/metrics/projects/{id}/check-alerts"})
	for _, kind := range []string{"velocity", "burndown", "prediction"} {
		routes = append(routes, struct{ method, path string }{"GET", "/metrics/sprints/{id}/" + kind})
	}
	for _, kind := range []string{"cycle-time", "flow-stages"} {
		routes = append(routes, struct{ method, path string }{"GET", "/metrics/work-items/{id}/" + kind})
	}
	routes = append(routes, struct{ method, path string }{"GET", "/metrics/teams/{id}/health"})
	if len(routes) != 44 {
		t.Fatalf("route inventory=%d", len(routes))
	}
	for _, route := range routes {
		t.Run(route.method+route.path, func(t *testing.T) {
			path := "/api/v1" + strings.ReplaceAll(route.path, "{id}", "00000000-0000-0000-0000-000000000001")
			w := httptest.NewRecorder()
			mux.ServeHTTP(w, httptest.NewRequest(route.method, path, nil))
			if w.Code != 401 {
				t.Fatalf("%s %s = %d %s", route.method, path, w.Code, w.Body.String())
			}
		})
	}
}
