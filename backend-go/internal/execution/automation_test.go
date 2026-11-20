package execution

import (
	"context"
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestAIAutomationWorkerPG(t *testing.T) {
	pool := database(t)
	ctx := context.Background()
	db, err := store.Open(ctx, pool.Config().ConnString())
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var item string
	if err := pool.QueryRow(ctx, `INSERT INTO work_items(id,title,description,type,status,priority,clarification_questions,project_id,reporter_id) VALUES(gen_random_uuid(),'自动化事项','原始描述','feature','needs_triage','high','[]'::json,$1::uuid,$1::uuid) RETURNING id::text`, project).Scan(&item); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `INSERT INTO automation_rules(id,project_id,name,trigger,action,action_config,is_active,created_by_id) VALUES(gen_random_uuid(),$1::uuid,'refine','work_item_updated','generate_ai_draft','{"kind":"requirement_refinement"}',true,$1::uuid)`, project); err != nil {
		t.Fatal(err)
	}
	tx, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback(ctx)
	if count, err := store.EnqueueWorkItemAutomationTx(ctx, tx, &projectForAutomation, item, 1, "work_item_updated", "http"); err != nil || count != 1 {
		t.Fatalf("enqueue=%d %v", count, err)
	}
	if err := tx.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	calls := 0
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		w.Header().Set("Content-Type", "application/json")
		if err := json.NewEncoder(w).Encode(map[string]any{"model": "gpt-4o", "choices": []any{map[string]any{"message": map[string]any{"content": `{"suggestions":{"title":{"value":"新标题","certainty":"fact","reason":"原文"}},"clarification_questions":[]}`}}}, "usage": map[string]int{"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5}}); err != nil {
			t.Error(err)
		}
	}))
	defer upstream.Close()
	client, err := ai.NewClient(config.AISettings{DefaultProvider: "openai", Providers: map[string]config.AIProviderSettings{"openai": {APIKey: "test", Model: "gpt-4o", APIBase: upstream.URL + "/v1"}}})
	if err != nil {
		t.Fatal(err)
	}
	options := DefaultOptions("automation")
	options.Maintenance.Generate = client.ChatCompletion
	options.AIProvider = "openai"
	options.AIModel = client.Model()
	worker := Worker{Pool: pool, Store: db, Options: options}
	if n, err := worker.PollOnce(ctx); err != nil || n != 1 {
		t.Fatalf("execute=%d %v", n, err)
	}
	if calls != 1 {
		t.Fatalf("provider calls=%d", calls)
	}
	count(t, pool, `SELECT count(*) FROM execution_jobs WHERE status='succeeded'`, 1)
	count(t, pool, `SELECT count(*) FROM execution_attempts WHERE status='succeeded' AND finished_at IS NOT NULL`, 1)
	count(t, pool, `SELECT count(*) FROM automation_runs WHERE status='success' AND draft_id IS NOT NULL`, 1)
	count(t, pool, `SELECT count(*) FROM ai_drafts WHERE status='pending'`, 1)
	count(t, pool, `SELECT count(*) FROM ai_usage_records WHERE total_tokens=5`, 1)
	if n, err := worker.PollOnce(ctx); err != nil || n != 0 || calls != 1 {
		t.Fatalf("replay reran provider: n=%d calls=%d %v", n, calls, err)
	}
}

var projectForAutomation = project
