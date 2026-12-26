package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

// healthHarness registers the readiness and admin health handlers on a fresh database.
func healthHarness(t *testing.T) *aiHarness {
	t.Helper()
	h := wikiHarness(t)
	cleanupTraceRows(t, h)
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health/readiness", h.Server.readiness)
	h.Server.RegisterSystemHealthRoutes(mux)
	h.Handler = mux
	h.Server.cfg.EventsRedisURL = os.Getenv("RDTOOLS_TEST_REDIS_URL")
	return h
}

// readinessResult decodes the readiness payload.
func readinessResult(t *testing.T, h *aiHarness) (int, map[string]any) {
	t.Helper()
	w := httptest.NewRecorder()
	h.Handler.ServeHTTP(w, httptest.NewRequest("GET", "/health/readiness", nil))
	var body map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &body); err != nil {
		t.Fatalf("readiness body: %v (%s)", err, w.Body.String())
	}
	return w.Code, body
}

func TestReadinessPG(t *testing.T) {
	h := healthHarness(t)
	if h.Server.cfg.EventsRedisURL == "" {
		t.Fatal("RDTOOLS_TEST_REDIS_URL must be set for the readiness test")
	}
	code, body := readinessResult(t, h)
	if code != 200 || body["status"] != "ok" {
		t.Fatalf("healthy readiness: %d %v", code, body)
	}
	components := body["components"].(map[string]any)
	database := components["database"].(map[string]any)
	if database["ok"] != true || database["latency_ms"] == nil {
		t.Fatalf("database component: %v", database)
	}
	redisComponent := components["redis"].(map[string]any)
	if redisComponent["ok"] != true || redisComponent["configured"] != true {
		t.Fatalf("redis component: %v", redisComponent)
	}
	queue := components["queue"].(map[string]any)
	for _, key := range []string{"ok", "oldest_pending_seconds", "leased_timeout_count", "failure_rate_1h"} {
		if _, present := queue[key]; !present {
			t.Fatalf("queue component missing %s: %v", key, queue)
		}
	}
	if queue["ok"] != true {
		t.Fatalf("queue should be healthy on an empty database: %v", queue)
	}

	// An unreachable Redis address is a real failed TCP connect and must degrade readiness.
	h.Server.cfg.EventsRedisURL = "redis://127.0.0.1:1/0"
	code, body = readinessResult(t, h)
	if code != 503 || body["status"] != "degraded" {
		t.Fatalf("redis down readiness: %d %v", code, body)
	}
	if body["components"].(map[string]any)["redis"].(map[string]any)["ok"] != false {
		t.Fatalf("redis should be down: %v", body)
	}
	h.Server.cfg.EventsRedisURL = os.Getenv("RDTOOLS_TEST_REDIS_URL")

	// An expired lease degrades the queue component.
	if _, err := h.Pool.Exec(context.Background(), `INSERT INTO execution_jobs(id,project_id,action,idempotency_key,payload,status,lineage_status,cancel_requested,attempt_count,lease_owner,lease_token,lease_expires_at)
		VALUES(gen_random_uuid(),$1::uuid,'scheduled_task',$2,'{"kind":"anomaly_scan","project_id":"x","scheduled_for":"2026-12-24T00:00:00Z"}'::json,'leased','system',false,1,'stuck-worker',gen_random_uuid(),clock_timestamp()-interval '1 hour')`, h.ProjectID, "stuck:"+harnessSuffix(t)); err != nil {
		t.Fatal(err)
	}
	code, body = readinessResult(t, h)
	if code != 503 || body["status"] != "degraded" {
		t.Fatalf("expired lease readiness: %d %v", code, body)
	}
	queue = body["components"].(map[string]any)["queue"].(map[string]any)
	if queue["leased_timeout_count"] != float64(1) || queue["ok"] != false {
		t.Fatalf("expired lease queue: %v", queue)
	}
}

func TestSystemHealthPG(t *testing.T) {
	h := healthHarness(t)
	ctx := context.Background()
	if _, err := h.Pool.Exec(ctx, `INSERT INTO execution_jobs(id,project_id,action,idempotency_key,payload,status,lineage_status,cancel_requested,attempt_count,error_code,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,'scheduled_task',$2,'{"kind":"anomaly_scan","project_id":"x","scheduled_for":"2026-12-24T00:00:00Z"}'::json,'failed','system',false,1,'scheduled_task_failed',now())`, h.ProjectID, "failed:"+harnessSuffix(t)); err != nil {
		t.Fatal(err)
	}
	var admin string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),$1,$2,true,'admin') RETURNING id::text`, "health-"+harnessSuffix(t), "health-"+harnessSuffix(t)+"@example.test").Scan(&admin); err != nil {
		t.Fatal(err)
	}
	adminToken, err := security.IssueToken(h.Server.cfg.JWTSecret, admin, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	w := projectCRUDRequest(h, adminToken, "GET", "/api/v1/admin/system-health", nil)
	projectCRUDExpect(t, w, 200)
	report := projectCRUDObjectResult(t, w)
	components := report["components"].(map[string]any)
	for _, key := range []string{"database", "redis", "queue"} {
		if _, present := components[key]; !present {
			t.Fatalf("component %s missing: %v", key, components)
		}
	}
	queue := report["queue"].(map[string]any)
	if queue["ok"] == nil {
		t.Fatalf("queue: %v", queue)
	}
	if _, present := report["scheduler"]; !present {
		t.Fatalf("scheduler missing: %v", report)
	}
	failed := report["recent_failed_jobs"].([]any)
	if len(failed) != 1 || failed[0].(map[string]any)["error_code"] != "scheduled_task_failed" {
		t.Fatalf("recent failures: %v", failed)
	}
	w = projectCRUDRequest(h, h.Token, "GET", "/api/v1/admin/system-health", nil)
	projectCRUDExpect(t, w, 403)
}
