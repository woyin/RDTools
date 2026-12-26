package api

import (
	"context"
	"net/http"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/execution"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"github.com/woyin/RDTools/backend-go/internal/security"
)

func TestAnomalyScanPG(t *testing.T) {
	h := wikiHarness(t)
	cleanupTraceRows(t, h)
	mux := http.NewServeMux()
	h.Server.RegisterMetricsRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_items(id,title,type,status,priority,project_id,reporter_id,clarification_questions,updated_at)
		SELECT gen_random_uuid(),'stuck','task','in_progress','medium',$1::uuid,$2::uuid,'[]',now()-interval '10 days' FROM generate_series(1,6)`, h.ProjectID, h.UserID); err != nil {
		t.Fatal(err)
	}
	detected, err := h.Server.store.DetectProjectAnomalies(ctx, h.ProjectID)
	if err != nil {
		t.Fatal(err)
	}
	if len(detected) != 1 || detected[0].Type != "bottleneck_buildup" || detected[0].MetricValue != 6 {
		t.Fatalf("detected: %+v", detected)
	}
	if ids, ok := detected[0].Evidence["work_item_ids"].([]string); !ok || len(ids) != 6 {
		t.Fatalf("evidence ids: %v", detected[0].Evidence)
	}
	count, err := h.Server.store.ScanProjectAnomalies(ctx, h.ProjectID)
	if err != nil || count != 1 {
		t.Fatalf("scan count=%d err=%v", count, err)
	}
	// A second scan refreshes the same row: the dedupe key keeps one row.
	if _, err := h.Server.store.ScanProjectAnomalies(ctx, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	var rows int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM metric_anomalies WHERE project_id=$1::uuid`, h.ProjectID).Scan(&rows); err != nil || rows != 1 {
		t.Fatalf("rows=%d err=%v", rows, err)
	}
	base := "/api/v1/metrics/projects/" + h.ProjectID
	list := wikiObjectList(t, h, base+"/anomalies")
	if len(list) != 1 || list[0]["type"] != "bottleneck_buildup" || list[0]["ai_status"] != "unavailable" {
		t.Fatalf("list: %v", list)
	}
	if list[0]["severity"] != "high" || list[0]["metric_value"] != float64(6) {
		t.Fatalf("fields: %v", list[0])
	}
	anomalyID := list[0]["id"].(string)
	evidence := list[0]["evidence"].(map[string]any)
	if len(evidence["work_item_ids"].([]any)) != 6 {
		t.Fatalf("evidence: %v", evidence)
	}

	thresholds := wikiObject(t, h, "GET", base+"/anomaly-thresholds", nil, 200)
	if thresholds["thresholds"].(map[string]any)["bottleneck_buildup"].(map[string]any)["max_stuck"] != float64(5) {
		t.Fatalf("default thresholds: %v", thresholds)
	}
	updated := wikiObject(t, h, "PUT", base+"/anomaly-thresholds", map[string]any{"thresholds": map[string]any{"bottleneck_buildup": map[string]any{"max_stuck": 10}}}, 200)
	if updated["thresholds"].(map[string]any)["bottleneck_buildup"].(map[string]any)["max_stuck"] != float64(10) {
		t.Fatalf("updated thresholds: %v", updated)
	}
	after, err := h.Server.store.ScanProjectAnomalies(ctx, h.ProjectID)
	if err != nil || after != 0 {
		t.Fatalf("rescan after threshold change: %d %v", after, err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM metric_anomalies WHERE project_id=$1::uuid`, h.ProjectID).Scan(&rows); err != nil || rows != 1 {
		t.Fatalf("rows after threshold change=%d err=%v", rows, err)
	}

	acknowledged := wikiObject(t, h, "POST", base+"/anomalies/"+anomalyID+"/acknowledge", map[string]any{}, 200)
	if acknowledged["acknowledged_at"] == nil {
		t.Fatalf("acknowledge: %v", acknowledged)
	}
	dismissed := wikiObject(t, h, "POST", base+"/anomalies/"+anomalyID+"/dismiss", map[string]any{}, 200)
	if dismissed["dismissed_at"] == nil {
		t.Fatalf("dismiss: %v", dismissed)
	}
	if visible := wikiObjectList(t, h, base+"/anomalies"); len(visible) != 0 {
		t.Fatalf("dismissed leaked: %v", visible)
	}
	if visible := wikiObjectList(t, h, base+"/anomalies?include_dismissed=true"); len(visible) != 1 {
		t.Fatalf("include_dismissed: %v", visible)
	}
	if filtered := wikiObjectList(t, h, base+"/anomalies?include_dismissed=true&type=wip_overload"); len(filtered) != 0 {
		t.Fatalf("type filter: %v", filtered)
	}
	// A rescan keeps the same deduped row and never erases acknowledge/dismiss
	// decisions: the decisions are part of the audit history.
	if _, err := h.Server.store.ScanProjectAnomalies(ctx, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, "SELECT count(*) FROM metric_anomalies WHERE project_id=$1::uuid AND acknowledged_at IS NOT NULL AND dismissed_at IS NOT NULL", h.ProjectID).Scan(&rows); err != nil || rows != 1 {
		t.Fatalf("decisions lost after rescan rows=%d err=%v", rows, err)
	}
	if err := h.Pool.QueryRow(ctx, "SELECT count(*) FROM metric_anomalies WHERE project_id=$1::uuid", h.ProjectID).Scan(&rows); err != nil || rows != 1 {
		t.Fatalf("rescan duplicated rows=%d err=%v", rows, err)
	}
	// Historical rows from earlier days survive a new scan untouched.
	if _, err := h.Pool.Exec(ctx, "INSERT INTO metric_anomalies(id,project_id,type,severity,metric_value,expected_range,evidence,ai_status,ai_analysis,dedupe_key,detected_at,created_at) VALUES(gen_random_uuid(),$1::uuid,'bottleneck_buildup','high',9,'{}','{}','unavailable','','bottleneck_buildup:2026-01-01',now()-interval '5 days',now()-interval '5 days')", h.ProjectID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Server.store.ScanProjectAnomalies(ctx, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, "SELECT count(*) FROM metric_anomalies WHERE project_id=$1::uuid AND dedupe_key='bottleneck_buildup:2026-01-01' AND metric_value=9", h.ProjectID).Scan(&rows); err != nil || rows != 1 {
		t.Fatalf("historical anomaly removed rows=%d err=%v", rows, err)
	}
	if err := h.Pool.QueryRow(ctx, "SELECT count(*) FROM metric_anomalies WHERE project_id=$1::uuid", h.ProjectID).Scan(&rows); err != nil || rows != 2 {
		t.Fatalf("history rows=%d err=%v", rows, err)
	}
	w := projectCRUDRequest(h, h.Token, "POST", base+"/anomalies/00000000-0000-0000-0000-0000000000ff/acknowledge", map[string]any{})
	projectCRUDExpect(t, w, 404)
	w = projectCRUDRequest(h, h.Token, "PUT", base+"/anomaly-thresholds", map[string]any{"thresholds": map[string]any{"unknown_kind": map[string]any{"x": 1}}})
	projectCRUDExpect(t, w, 422)

	var outsider string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),$1,$2,true,'member') RETURNING id::text`, "anom-"+harnessSuffix(t), "anom-"+harnessSuffix(t)+"@example.test").Scan(&outsider); err != nil {
		t.Fatal(err)
	}
	outsiderToken, err := security.IssueToken(h.Server.cfg.JWTSecret, outsider, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct{ method, path string }{{"GET", base + "/anomalies"}, {"GET", base + "/anomaly-thresholds"}, {"POST", base + "/anomalies/" + anomalyID + "/dismiss"}} {
		w := projectCRUDRequest(h, outsiderToken, tc.method, tc.path, map[string]any{})
		if w.Code != 403 {
			t.Fatalf("non-member %s %s: %d %s", tc.method, tc.path, w.Code, w.Body.String())
		}
	}
}

// TestAnomalyScanWorkerPG proves the scheduler kind reaches the worker and
// persists deduped anomalies in a fenced transaction.
func TestAnomalyScanWorkerPG(t *testing.T) {
	h := wikiHarness(t)
	cleanupTraceRows(t, h)
	ctx := context.Background()
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_items(id,title,type,status,priority,project_id,reporter_id,clarification_questions,updated_at)
		SELECT gen_random_uuid(),'stuck','task','in_progress','medium',$1::uuid,$2::uuid,'[]',now()-interval '10 days' FROM generate_series(1,6)`, h.ProjectID, h.UserID); err != nil {
		t.Fatal(err)
	}
	tx, err := h.Pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	created, err := scheduler.Enqueue(ctx, tx, h.ProjectID, scheduler.AnomalyScan, scheduler.AnomalyWindow(time.Now()), false)
	if err != nil || !created {
		t.Fatalf("enqueue created=%v err=%v", created, err)
	}
	if err := tx.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	worker := execution.Worker{Pool: h.Pool, Store: h.Server.store, Options: execution.DefaultOptions("anomaly-scan-test")}
	if count, err := worker.PollOnce(ctx); err != nil || count != 1 {
		t.Fatalf("poll count=%d err=%v", count, err)
	}
	var rows int
	var status string
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM metric_anomalies WHERE project_id=$1::uuid`, h.ProjectID).Scan(&rows); err != nil || rows != 1 {
		t.Fatalf("anomaly rows=%d err=%v", rows, err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT status FROM execution_jobs WHERE action='scheduled_task'`).Scan(&status); err != nil || status != "succeeded" {
		t.Fatalf("job status=%q err=%v", status, err)
	}
}

// TestAnomalyThresholdValidationPG rejects unknown field names, non-numeric
// values and out-of-range thresholds while accepting the documented bounds.
func TestAnomalyThresholdValidationPG(t *testing.T) {
	h := wikiHarness(t)
	cleanupTraceRows(t, h)
	mux := http.NewServeMux()
	h.Server.RegisterMetricsRoutes(mux)
	h.Handler = mux
	base := "/api/v1/metrics/projects/" + h.ProjectID + "/anomaly-thresholds"

	invalid := []struct {
		name string
		body map[string]any
	}{
		{"unknown field", map[string]any{"thresholds": map[string]any{"cycle_time_spike": map[string]any{"sigam": 2}}}},
		{"mixed unknown field", map[string]any{"thresholds": map[string]any{"cycle_time_spike": map[string]any{"sigma": 2, "extra": 1}}}},
		{"empty type map", map[string]any{"thresholds": map[string]any{"cycle_time_spike": map[string]any{}}}},
		{"non numeric", map[string]any{"thresholds": map[string]any{"cycle_time_spike": map[string]any{"sigma": "abc"}}}},
		{"sigma zero", map[string]any{"thresholds": map[string]any{"cycle_time_spike": map[string]any{"sigma": 0}}}},
		{"sigma negative", map[string]any{"thresholds": map[string]any{"cycle_time_spike": map[string]any{"sigma": -1}}}},
		{"sigma too large", map[string]any{"thresholds": map[string]any{"cycle_time_spike": map[string]any{"sigma": 100}}}},
		{"drop positive", map[string]any{"thresholds": map[string]any{"throughput_drop": map[string]any{"pct": 5}}}},
		{"drop below -100", map[string]any{"thresholds": map[string]any{"throughput_drop": map[string]any{"pct": -150}}}},
		{"wip zero", map[string]any{"thresholds": map[string]any{"wip_overload": map[string]any{"over_limit_count": 0}}}},
		{"wip fractional", map[string]any{"thresholds": map[string]any{"wip_overload": map[string]any{"over_limit_count": 2.5}}}},
		{"stuck negative", map[string]any{"thresholds": map[string]any{"bottleneck_buildup": map[string]any{"max_stuck": -1}}}},
		{"stuck fractional", map[string]any{"thresholds": map[string]any{"bottleneck_buildup": map[string]any{"max_stuck": 1.5}}}},
		{"defect negative", map[string]any{"thresholds": map[string]any{"defect_spike": map[string]any{"pct": -1}}}},
		{"defect too large", map[string]any{"thresholds": map[string]any{"defect_spike": map[string]any{"pct": 100000}}}},
	}
	for _, tc := range invalid {
		w := projectCRUDRequest(h, h.Token, "PUT", base, tc.body)
		if w.Code != 422 {
			t.Errorf("%s: expected 422, got %d %s", tc.name, w.Code, w.Body.String())
		}
	}
	// Nothing invalid may have been persisted.
	thresholds := wikiObject(t, h, "GET", base, nil, 200)
	if thresholds["thresholds"].(map[string]any)["cycle_time_spike"].(map[string]any)["sigma"] != float64(2) {
		t.Fatalf("invalid writes leaked: %v", thresholds)
	}

	valid := []struct {
		name string
		body map[string]any
	}{
		{"sigma lower bound", map[string]any{"thresholds": map[string]any{"cycle_time_spike": map[string]any{"sigma": 0.5}}}},
		{"drop lower bound", map[string]any{"thresholds": map[string]any{"throughput_drop": map[string]any{"pct": -100}}}},
		{"wip lower bound", map[string]any{"thresholds": map[string]any{"wip_overload": map[string]any{"over_limit_count": 1}}}},
		{"stuck zero", map[string]any{"thresholds": map[string]any{"bottleneck_buildup": map[string]any{"max_stuck": 0}}}},
		{"defect zero", map[string]any{"thresholds": map[string]any{"defect_spike": map[string]any{"pct": 0}}}},
	}
	for _, tc := range valid {
		w := projectCRUDRequest(h, h.Token, "PUT", base, tc.body)
		if w.Code != 200 {
			t.Errorf("%s: expected 200, got %d %s", tc.name, w.Code, w.Body.String())
		}
	}
}
