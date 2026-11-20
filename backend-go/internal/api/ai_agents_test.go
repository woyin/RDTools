package api

import (
	"bufio"
	"context"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/execution"
)

type diagnosticAgentHandler struct {
	execution.JobHandler
	t *testing.T
}

func (h diagnosticAgentHandler) Execute(ctx context.Context, job execution.Job) error {
	err := h.JobHandler.Execute(ctx, job)
	if err != nil {
		h.t.Logf("%s execution failed: %v", job.Action, err)
	}
	return err
}

func agentRouteMux(s *Server, enableCoding bool) *http.ServeMux {
	mux := http.NewServeMux()
	s.RegisterProjectCRUDRoutes(mux)
	s.RegisterAIAgentsRoutes(mux)
	if enableCoding {
		s.RegisterCodeAgentRoutesWithCatalog(mux, []CodingAgentInfo{{Name: "test", Transport: "stdio", Enabled: true, Default: true}})
	} else {
		s.RegisterCodeAgentRoutes(mux)
	}
	mux.Handle("/", s.Handler())
	return mux
}

func TestAgentRoutesRegistration(t *testing.T) {
	mux := agentRouteMux(&Server{}, false)
	for _, tc := range []struct{ method, path string }{
		{"POST", "/ai/agents/run"}, {"GET", "/ai/agents/runs"}, {"GET", "/ai/agents/runs/id"}, {"GET", "/ai/agents/runs/id/stream"}, {"POST", "/ai/agents/runs/id/cancel"}, {"POST", "/ai/agents/runs/id/retry"},
		{"GET", "/code-agent/agents"}, {"POST", "/code-agent/runs"}, {"GET", "/code-agent/runs"}, {"GET", "/code-agent/runs/id"}, {"POST", "/code-agent/runs/id/cancel"}, {"POST", "/projects/id/coding-agent-runs"},
		{"GET", "/projects/id/coding-agent-runs"},
	} {
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, httptest.NewRequest(tc.method, "/api/v1"+tc.path, nil))
		if w.Code != 401 {
			t.Errorf("%s %s returned %d", tc.method, tc.path, w.Code)
		}
	}
}

func TestAgentRoutesLifecyclePG(t *testing.T) {
	ctx := context.Background()
	h := wikiHarness(t)
	t.Cleanup(func() {
		for _, table := range []string{"run_events", "coding_agent_run_events", "delivery_artifacts", "execution_jobs", "agent_runs", "coding_agent_runs", "repositories"} {
			if _, err := h.Pool.Exec(ctx, "DELETE FROM "+table); err != nil {
				t.Error(err)
			}
		}
	})
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		raw, _ := io.ReadAll(r.Body)
		if r.Method != "POST" || !strings.Contains(string(raw), "Summarize") {
			t.Error("unexpected model request")
		}
		w.Header().Set("Content-Type", "application/json")
		fmt.Fprint(w, `{"model":"gpt-4o-mini","choices":[{"message":{"content":"confirmed"}}],"usage":{"prompt_tokens":4,"completion_tokens":1,"total_tokens":5}}`)
	}))
	defer upstream.Close()
	h.Server.cfg.AI = openAISettings("mock", "gpt-4o-mini", upstream.URL)
	h.Server.cfg.WorkspaceRoot = t.TempDir()
	h.Server.cfg.DeliveryArtifactRoot = t.TempDir()
	h.Handler = agentRouteMux(h.Server, true)
	var repo string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO repositories(id,project_id,name,url,default_branch) VALUES(gen_random_uuid(),$1::uuid,'test','https://example.test/test','main') RETURNING id::text`, h.ProjectID).Scan(&repo); err != nil {
		t.Fatal(err)
	}
	const base = "/api/v1/ai/agents"
	in := map[string]any{"goal": "Summarize", "project_id": h.ProjectID, "operation_id": "test-duplicate"}
	run := wikiObject(t, h, "POST", base+"/run", in, 201)
	id := run["id"].(string)
	if clone := wikiObject(t, h, "POST", base+"/run", in, 201); clone["id"] != id {
		t.Fatal("operation id replay created a new run")
	}
	in["goal"] = "Different"
	wikiObject(t, h, "POST", base+"/run", in, 409)
	wikiObject(t, h, "GET", base+"/runs?project_id="+h.ProjectID, nil, 200)
	server := httptest.NewServer(h.Handler)
	defer server.Close()
	streamCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	request, err := http.NewRequestWithContext(streamCtx, "GET", server.URL+base+"/runs/"+id+"/stream", nil)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Authorization", "Bearer "+h.Token)
	response, err := server.Client().Do(request)
	if err != nil {
		t.Fatal(err)
	}
	stream := bufio.NewReader(response.Body)
	line, err := stream.ReadString('\n')
	response.Body.Close()
	if err != nil || line != "id: 1\n" || response.StatusCode != 200 {
		t.Fatalf("SSE status=%d line=%q err=%v", response.StatusCode, line, err)
	}
	options := execution.DefaultOptions("agents-test")
	options.Handlers = make(map[execution.HandlerKey]execution.JobHandler)
	execution.RegisterAgentJobHandlers(options.Handlers, h.Server.store, execution.AgentJobOptions{Config: h.Server.cfg, Code: func(_ context.Context, task execution.CodingRunTask) (execution.CodingRunResult, error) {
		if task.RepositoryID != repo || !strings.HasPrefix(task.Workspace, h.Server.cfg.WorkspaceRoot) {
			t.Error("coding task binding mismatch")
		}
		return execution.CodingRunResult{Summary: "created", Diff: "test diff", ChangedFiles: []string{"README.md"}}, nil
	}})
	for key, handler := range options.Handlers {
		options.Handlers[key] = diagnosticAgentHandler{handler, t}
	}
	worker := execution.Worker{Pool: h.Pool, Store: h.Server.store, Options: options}
	poll := func() {
		t.Helper()
		if count, err := worker.PollOnce(ctx); err != nil || count != 1 {
			t.Fatalf("poll count=%d err=%v", count, err)
		}
	}
	poll()
	completed := wikiObject(t, h, "GET", base+"/runs/"+id, nil, 200)
	if completed["status"] != "completed" || completed["answer"] != "confirmed" {
		t.Fatal(completed)
	}
	wikiObject(t, h, "POST", base+"/runs/"+id+"/retry", nil, 409)
	recovering := wikiObject(t, h, "POST", base+"/run", map[string]any{"goal": "Summarize after retry", "project_id": h.ProjectID}, 201)
	retryID := recovering["id"].(string)
	if _, err := h.Pool.Exec(ctx, `WITH expired AS (
	 UPDATE execution_jobs SET status='running',attempt_count=1,lease_owner='expired-worker',lease_token=gen_random_uuid(),lease_expires_at=now()-interval '1 minute'
	 WHERE agent_run_id=$1::uuid RETURNING id,lease_owner,lease_token
	) INSERT INTO execution_attempts(id,job_id,attempt,lease_token,lease_owner,status,started_at)
	 SELECT gen_random_uuid(),id,1,lease_token,lease_owner,'running',now()-interval '2 minutes' FROM expired`, retryID); err != nil {
		t.Fatal(err)
	}
	if count, err := worker.PollOnce(ctx); err != nil || count != 0 {
		t.Fatalf("recovery poll count=%d err=%v", count, err)
	}
	failed := wikiObject(t, h, "GET", base+"/runs/"+retryID, nil, 200)
	if failed["status"] != "failed" {
		t.Fatal(failed)
	}
	wikiObject(t, h, "POST", base+"/runs/"+retryID+"/retry", nil, 200)
	poll()
	retried := wikiObject(t, h, "GET", base+"/runs/"+retryID, nil, 200)
	if retried["status"] != "completed" || retried["attempt"] != float64(2) {
		t.Fatal(retried)
	}
	codeBase := "/api/v1/code-agent"
	agents := customFieldsRequest(h, h.Token, "GET", codeBase+"/agents", nil)
	if agents.Code != 200 || !strings.Contains(agents.Body.String(), `"name":"test"`) {
		t.Fatal(agents.Body.String())
	}
	pending := wikiObject(t, h, "POST", codeBase+"/runs", map[string]any{"repository_id": repo, "prompt": "Write tests"}, 201)
	state := wikiObject(t, h, "POST", codeBase+"/runs/"+pending["id"].(string)+"/cancel", nil, 200)
	if state["status"] != "cancelled" {
		t.Fatal(state)
	}
	coding := wikiObject(t, h, "POST", "/api/v1/projects/"+h.ProjectID+"/coding-agent-runs", map[string]any{"prompt": "Update docs"}, 201)
	poll()
	coding = wikiObject(t, h, "GET", codeBase+"/runs/"+coding["id"].(string), nil, 200)
	if coding["status"] != "completed" || coding["diff"] != "test diff" {
		t.Fatal(coding)
	}
	wikiObject(t, h, "GET", codeBase+"/runs?project_id="+h.ProjectID, nil, 200)
	var artifacts int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM delivery_artifacts WHERE run_id=$1::uuid`, coding["id"]).Scan(&artifacts); err != nil || artifacts != 1 {
		t.Fatalf("artifacts=%d err=%v", artifacts, err)
	}
}
