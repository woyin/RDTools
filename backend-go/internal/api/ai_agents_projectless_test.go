package api

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/execution"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
)

func TestAgentProjectlessRunPG(t *testing.T) {
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, `{"model":"gpt-4o-mini","choices":[{"message":{"content":"Projectless answer"}}]}`)
	}))
	t.Cleanup(upstream.Close)
	settings := openAISettings("mock", "gpt-4o-mini", upstream.URL)
	h := newAICorePG(t, settings)
	ctx := context.Background()
	var version string
	if err := h.Pool.QueryRow(ctx, "SELECT version_num FROM alembic_version").Scan(&version); err != nil || version != "20261120_0041" || len(migrate.Supported()) != 88 {
		t.Fatalf("migration head=%q revisions=%d err=%v", version, len(migrate.Supported()), err)
	}
	mux := http.NewServeMux()
	h.Server.RegisterAIAgentsRoutes(mux)
	h.Handler = mux
	const endpoint = "/api/v1/ai/agents"
	run := wikiObject(t, h, "POST", endpoint+"/run", map[string]any{"goal": "Help without a project"}, 201)
	id := run["id"].(string)
	if run["project_id"] != nil {
		t.Fatalf("unexpected project: %v", run["project_id"])
	}
	options := execution.DefaultOptions("projectless-agent-test")
	options.Handlers = make(map[execution.HandlerKey]execution.JobHandler)
	execution.RegisterAgentJobHandlers(options.Handlers, h.Server.store, execution.AgentJobOptions{Config: h.Server.cfg})
	for key, handler := range options.Handlers {
		options.Handlers[key] = diagnosticAgentHandler{handler, t}
	}
	worker := execution.Worker{Pool: h.Pool, Store: h.Server.store, Options: options}
	if n, err := worker.PollOnce(ctx); err != nil || n != 1 {
		t.Fatalf("poll count=%d err=%v", n, err)
	}
	done := wikiObject(t, h, "GET", endpoint+"/runs/"+id, nil, 200)
	if done["status"] != "completed" || done["answer"] != "Projectless answer" {
		t.Fatalf("run=%v", done)
	}
	var status string
	var nullable bool
	var events int
	err := h.Pool.QueryRow(ctx, `SELECT status,project_id IS NULL,
 (SELECT count(*) FROM run_events WHERE run_id=$1::uuid AND (type='done' OR (type='started' AND payload::jsonb->>'project_budget'='skipped_no_project')))
 FROM execution_jobs WHERE agent_run_id=$1::uuid`, id).Scan(&status, &nullable, &events)
	if err != nil || status != "succeeded" || !nullable || events != 2 {
		t.Fatalf("job=%s null=%v events=%d err=%v", status, nullable, events, err)
	}
}

func TestAgentProjectlessExpiredLeaseRecoveryPG(t *testing.T) {
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, `{"model":"gpt-4o-mini","choices":[{"message":{"content":"Projectless answer"}}]}`)
	}))
	t.Cleanup(upstream.Close)
	settings := openAISettings("mock", "gpt-4o-mini", upstream.URL)
	h := newAICorePG(t, settings)
	ctx := context.Background()

	mux := http.NewServeMux()
	h.Server.RegisterAIAgentsRoutes(mux)
	h.Handler = mux
	const endpoint = "/api/v1/ai/agents"
	run := wikiObject(t, h, "POST", endpoint+"/run", map[string]any{"goal": "Help without a project"}, 201)
	id := run["id"].(string)
	if run["project_id"] != nil {
		t.Fatalf("unexpected project: %v", run["project_id"])
	}
	options := execution.DefaultOptions("projectless-agent-test")
	options.Handlers = make(map[execution.HandlerKey]execution.JobHandler)
	execution.RegisterAgentJobHandlers(options.Handlers, h.Server.store, execution.AgentJobOptions{Config: h.Server.cfg})
	for key, handler := range options.Handlers {
		options.Handlers[key] = diagnosticAgentHandler{handler, t}
	}
	worker := execution.Worker{Pool: h.Pool, Store: h.Server.store, Options: options}
	var job string
	if err := h.Pool.QueryRow(ctx, `UPDATE execution_jobs SET status='leased', attempt_count=1,
 lease_token=gen_random_uuid(), lease_owner='expired-worker', lease_expires_at=now()-interval '1 second'
 WHERE agent_run_id=$1::uuid AND project_id IS NULL RETURNING id::text`, id).Scan(&job); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO execution_attempts(id,job_id,attempt,lease_token,lease_owner,status,started_at,created_at,updated_at)
 SELECT gen_random_uuid(),id,1,lease_token,lease_owner,'leased',now()-interval '2 seconds',now(),now()
 FROM execution_jobs WHERE id=$1::uuid`, job); err != nil {
		t.Fatal(err)
	}
	if n, err := worker.PollOnce(ctx); err != nil || n != 0 {
		t.Fatalf("recovery poll count=%d err=%v", n, err)
	}
	var jobStatus, attemptStatus, code, runStatus string
	var closed bool
	if err := h.Pool.QueryRow(ctx, `SELECT j.status,a.status,j.error_code,r.status,a.finished_at IS NOT NULL
 FROM execution_jobs j JOIN execution_attempts a ON a.job_id=j.id AND a.attempt=1
 JOIN agent_runs r ON r.id=j.agent_run_id WHERE j.id=$1::uuid`, job).Scan(&jobStatus, &attemptStatus, &code, &runStatus, &closed); err != nil || jobStatus != "failed" || attemptStatus != "failed" || code != "lease_expired" || runStatus != "failed" || !closed {
		t.Fatalf("recovery job=%s attempt=%s code=%s run=%s closed=%v err=%v", jobStatus, attemptStatus, code, runStatus, closed, err)
	}
	retry := wikiObject(t, h, "POST", endpoint+"/runs/"+id+"/retry", nil, 200)
	if retry["status"] != "pending" || retry["job_id"] != job || retry["attempt"] != float64(2) {
		t.Fatalf("retry=%v", retry)
	}
	if n, err := worker.PollOnce(ctx); err != nil || n != 1 {
		t.Fatalf("poll count=%d err=%v", n, err)
	}
	done := wikiObject(t, h, "GET", endpoint+"/runs/"+id, nil, 200)
	if done["status"] != "completed" || done["answer"] != "Projectless answer" {
		t.Fatalf("run=%v", done)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT j.status,a.status,a.finished_at IS NOT NULL
 FROM execution_jobs j JOIN execution_attempts a ON a.job_id=j.id AND a.attempt=2
 WHERE j.id=$1::uuid AND j.project_id IS NULL AND j.attempt_count=2`, job).Scan(&jobStatus, &attemptStatus, &closed); err != nil || jobStatus != "succeeded" || attemptStatus != "succeeded" || !closed {
		t.Fatalf("retry job=%s attempt=%s closed=%v err=%v", jobStatus, attemptStatus, closed, err)
	}
}
