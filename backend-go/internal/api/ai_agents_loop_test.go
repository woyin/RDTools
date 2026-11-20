package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/execution"
)

func TestAgentToolLoopAndTestCaseApprovalPG(t *testing.T) {
	ctx := context.Background()
	h := newAICorePG(t, openAISettings("", "", ""))
	mux := http.NewServeMux()
	h.Server.RegisterAIAgentsRoutes(mux)
	h.Server.RegisterApprovalsRoutes(mux)
	h.Handler = mux
	var rounds atomic.Int32
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var input struct{ Messages []struct{ Content string } }
		if err := json.NewDecoder(r.Body).Decode(&input); err != nil {
			t.Error(err)
			w.WriteHeader(400)
			return
		}
		var content string
		switch rounds.Add(1) {
		case 1:
			content = `{"tool":"project_summary","arguments":{}}`
		case 2:
			last := input.Messages[len(input.Messages)-1].Content
			if !strings.Contains(last, "Tool observation:") || !strings.Contains(last, h.ProjectID) {
				t.Errorf("missing project observation: %s", last)
			}
			content = `{"tool":"create_test_case","arguments":{"title":"Agent case"}}`
		default:
			t.Error("unexpected provider call")
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{"model": "gpt-4o-mini", "choices": []any{map[string]any{"message": map[string]string{"content": content}}}})
	}))
	defer upstream.Close()
	h.Server.cfg.AI = openAISettings("mock", "gpt-4o-mini", upstream.URL)
	options := execution.DefaultOptions("agent-loop-test")
	options.Handlers = make(map[execution.HandlerKey]execution.JobHandler)
	execution.RegisterAgentJobHandlers(options.Handlers, h.Server.store, execution.AgentJobOptions{Config: h.Server.cfg})
	for key, handler := range options.Handlers {
		options.Handlers[key] = diagnosticAgentHandler{handler, t}
	}
	worker := execution.Worker{Pool: h.Pool, Store: h.Server.store, Options: options}
	poll := func() {
		t.Helper()
		if n, err := worker.PollOnce(ctx); err != nil || n != 1 {
			t.Fatalf("poll count=%d err=%v", n, err)
		}
	}
	run := wikiObject(t, h, "POST", "/api/v1/ai/agents/run", map[string]any{"project_id": h.ProjectID, "goal": "Write a test case"}, 201)["id"].(string)
	poll()
	var status, approval string
	var steps, events, cases int
	if err := h.Pool.QueryRow(ctx, `SELECT status,coalesce(approval_request_id::text,''),step_count,(SELECT count(*) FROM run_events WHERE run_id=r.id AND type IN ('tool_result','approval_required')),(SELECT count(*) FROM test_cases WHERE project_id=r.project_id) FROM agent_runs r WHERE id=$1::uuid`, run).Scan(&status, &approval, &steps, &events, &cases); err != nil {
		t.Fatal(err)
	}
	if status != "awaiting_approval" || approval == "" || steps != 2 || events != 2 || cases != 0 {
		t.Fatalf("status=%s approval=%s steps=%d events=%d cases=%d", status, approval, steps, events, cases)
	}
	wikiObject(t, h, "POST", "/api/v1/approvals/"+approval+"/decision", map[string]any{"status": "approved"}, 200)
	poll()
	if err := h.Pool.QueryRow(ctx, `SELECT status,(SELECT count(*) FROM test_cases WHERE project_id=r.project_id AND title='Agent case') FROM agent_runs r WHERE id=$1::uuid`, run).Scan(&status, &cases); err != nil {
		t.Fatal(err)
	}
	if status != "completed" || cases != 1 || rounds.Load() != 2 {
		t.Fatalf("status=%s cases=%d rounds=%d", status, cases, rounds.Load())
	}
}
