package api

import (
	"context"
	"net/http"
	"strings"
	"testing"
)

func TestMetricsDefectPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	mux := http.NewServeMux()
	h.Server.RegisterMetricsRoutes(mux)
	h.Server.RegisterDefectAnalysisRoutes(mux)
	h.Handler = mux
	if _, err := h.Pool.Exec(context.Background(), `UPDATE work_items SET type='bug',status='closed',created_at=now()-interval '2 days',updated_at=now() WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	do := func(path string) map[string]any {
		w := projectCRUDRequest(h, h.Token, "GET", path, nil)
		projectCRUDExpect(t, w, 200)
		return projectCRUDObjectResult(t, w)
	}
	prefix := "/api/v1/metrics/projects/" + h.ProjectID + "/"
	for _, kind := range []string{"cycle-time", "lead-time", "throughput", "wip", "bottlenecks", "dashboard", "dora", "quality-trends", "ai-efficiency", "git-metrics", "cicd-metrics", "velocity-trend", "delivery-prediction"} {
		v := do(prefix + kind)
		if kind == "lead-time" {
			if v["summary"].(map[string]any)["avg"].(float64) < 47.9 {
				t.Fatal(v)
			}
		}
		if kind == "throughput" && v["current_count"] != float64(1) {
			t.Fatal(v)
		}
	}
	for _, kind := range []string{"defect-metrics", "defect-trend", "defect-distribution"} {
		v := do("/api/v1/defect-analysis/projects/" + h.ProjectID + "/" + kind)
		if kind == "defect-metrics" && (v["total_defects"] != float64(1) || v["avg_resolution_days"] != float64(2)) {
			t.Fatal(v)
		}
		if kind == "defect-trend" && len(v["trend"].([]any)) != 31 {
			t.Fatal(v)
		}
	}
	w := projectCRUDRequest(h, h.Token, "GET", prefix+"anomalies", nil)
	projectCRUDExpect(t, w, 200)
	if !strings.HasPrefix(strings.TrimSpace(w.Body.String()), "[") {
		t.Fatalf("anomalies must return a persisted array: %s", w.Body.String())
	}
	do("/api/v1/metrics/work-items/" + h.ItemID + "/cycle-time")
	do("/api/v1/metrics/work-items/" + h.ItemID + "/flow-stages")
}
