package api

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/execution"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func aiCoreMux(s *Server) *http.ServeMux {
	mux := http.NewServeMux()
	mux.Handle("/", s.Handler())
	s.RegisterAIRemainingRoutes(mux)
	s.RegisterAISDLCRoutes(mux)
	s.RegisterAISearchRoutes(mux)
	return mux
}

func TestAICoreRouteComposition(t *testing.T) {
	s := New(config.Config{}, nil)
	mux := aiCoreMux(s)
	routes := []string{
		"GET /api/v1/ai/decision-metrics", "POST /api/v1/ai/chat", "POST /api/v1/ai/summarize",
		"POST /api/v1/ai/project-reports/drafts", "GET /api/v1/ai/project-reports/drafts/tasks/1", "POST /api/v1/ai/project-reports/drafts/tasks/1/cancel",
		"GET /api/v1/ai/project-reports/drafts", "PUT /api/v1/ai/project-reports/drafts/1", "POST /api/v1/ai/project-reports/drafts/1/decision", "GET /api/v1/ai/project-reports",
		"POST /api/v1/ai-sdlc/preview", "POST /api/v1/ai-sdlc/drafts", "GET /api/v1/ai-sdlc/drafts/1", "PUT /api/v1/ai-sdlc/drafts/1", "GET /api/v1/ai-sdlc/drafts", "POST /api/v1/ai-sdlc/drafts/1/adopt", "POST /api/v1/ai-sdlc/apply",
		"POST /api/v1/search/nl-query", "POST /api/v1/search/suggest-filters", "POST /api/v1/search/explain-results",
	}
	for route := range aiAnalysisRoutes {
		routes = append(routes, "POST /api/v1/ai/"+route)
	}
	if len(routes) != 35 {
		t.Fatalf("got %d active routes", len(routes))
	}
	for _, route := range routes {
		method, path, _ := strings.Cut(route, " ")
		req := httptest.NewRequest(method, path, nil)
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, req)
		if w.Code != 401 {
			t.Errorf("%s: %d %s", route, w.Code, w.Body)
		}
	}
}

func newAICorePG(t *testing.T, settings config.AISettings) *aiHarness {
	t.Helper()
	raw := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if raw == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL required")
	}
	ctx := context.Background()
	conn, err := pgx.Connect(ctx, raw)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { conn.Close(ctx) })
	schema := "ai_core_" + harnessSuffix(t)
	identifier := pgx.Identifier{schema}.Sanitize()
	if _, err := conn.Exec(ctx, "CREATE SCHEMA "+identifier); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := conn.Exec(ctx, "DROP SCHEMA "+identifier+" CASCADE"); err != nil {
			t.Error(err)
		}
	})
	if _, err := migrate.Run(ctx, conn, schema, "up", "head"); err != nil {
		t.Fatal(err)
	}
	uri, err := url.Parse(raw)
	if err != nil {
		t.Fatal(err)
	}
	params := uri.Query()
	params.Set("search_path", schema)
	uri.RawQuery = params.Encode()
	pool, err := pgxpool.New(ctx, uri.String())
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	db, err := store.Open(ctx, uri.String())
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(db.Close)
	cfg := config.Config{DatabaseURL: uri.String(), Environment: "test", JWTSecret: "ai-core-test", AI: settings}
	s := New(cfg, db)
	h := &aiHarness{Server: s, Handler: aiCoreMux(s), Pool: pool, ItemTitle: "Scoped source item"}
	if err := pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),'core','core@example.test',true,'admin') RETURNING id::text`).Scan(&h.UserID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id) VALUES(gen_random_uuid(),'CORE','Core','active',$1::uuid) RETURNING id::text`, h.UserID).Scan(&h.ProjectID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO work_items(id,project_id,title,type,status,priority,number,reporter_id,clarification_questions) VALUES(gen_random_uuid(),$1::uuid,$2,'task','needs_triage','high',100,$3::uuid,'[]'::json) RETURNING id::text`, h.ProjectID, h.ItemTitle, h.UserID).Scan(&h.ItemID); err != nil {
		t.Fatal(err)
	}
	h.Token, err = security.IssueToken(cfg.JWTSecret, h.UserID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	return h
}

func TestAICoreHTTPAndPersistencePG(t *testing.T) {
	var calls atomic.Int32
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		if r.URL.Path != "/chat/completions" || r.Method != "POST" || r.Header.Get("Authorization") != "Bearer test-key" {
			t.Errorf("unexpected upstream request %s %s", r.Method, r.URL.Path)
		}
		body, err := io.ReadAll(r.Body)
		if err != nil {
			t.Error(err)
			return
		}
		content := `{"summary":"摘要","key_points":["要点"]}`
		switch {
		case strings.Contains(string(body), "RQL"):
			content = `{"rql":"priority = high OR priority = low ORDER BY updated DESC","confidence":1.5}`
		case strings.Contains(string(body), "项目报告"):
			content = `{"summary":"报告日期 2026","highlights":[],"risks":[],"next_steps":[]}`
			if strings.Contains(string(body), "修复上次输出") {
				content = `{"summary":"报告日期 {{period.start}}","highlights":[],"risks":[],"next_steps":[]}`
			}
		case strings.Contains(string(body), "只读助手"):
			content = `{"tool":"read_work_item","arguments":{"key":"CORE-100"}}`
			if strings.Contains(string(body), "服务端只读工具结果") {
				content = "请查看 CORE-100。"
			}
		case strings.Contains(string(body), "只报告相似度"):
			content = ` {"duplicates":[]} `
		case strings.Contains(string(body), "提取 action_items"):
			content = `{"action_items":[{"title":"行动事项","type":"task"}],"decisions":[],"risks":[]}`
		case strings.Contains(string(body), "筛选建议"):
			content = `{"suggestions":[]}`
		case strings.Contains(string(body), "解释搜索结果"):
			content = `{"summary":"结果概要"}`
		}
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]any{"id": "fake", "choices": []any{map[string]any{"message": map[string]string{"content": content}, "finish_reason": "stop"}}, "usage": map[string]int{"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11}})
	}))
	defer upstream.Close()
	settings := openAISettings("test-key", "gpt-4o-mini", upstream.URL)
	h := newAICorePG(t, settings)
	ctx := context.Background()
	body := map[string]any{"project_id": h.ProjectID, "query": "high or low"}
	request := func(method, path string, body any, status int) *httptest.ResponseRecorder {
		t.Helper()
		w := customFieldsRequest(h, h.Token, method, path, body)
		if w.Code != status {
			t.Fatalf("%s %s: got %d want %d: %s", method, path, w.Code, status, w.Body)
		}
		return w
	}
	object := func(w *httptest.ResponseRecorder) map[string]any {
		t.Helper()
		result := map[string]any{}
		if err := json.Unmarshal(w.Body.Bytes(), &result); err != nil {
			t.Fatal(err)
		}
		return result
	}
	if _, err := h.Pool.Exec(ctx, `WITH other AS (INSERT INTO projects(id,key,name,status,owner_id) VALUES(gen_random_uuid(),'OTHER','Other','active',$1::uuid) RETURNING id) INSERT INTO work_items(id,project_id,title,type,status,priority,clarification_questions) SELECT gen_random_uuid(),id,'out-of-scope','task','needs_triage','high','[]'::json FROM other`, h.UserID); err != nil {
		t.Fatal(err)
	}
	h.setSettings(t, `{"monthly_token_budget":10}`)
	request("POST", "/api/v1/search/nl-query", body, 429)
	if calls.Load() != 0 {
		t.Fatal("budget check reached provider")
	}
	h.setSettings(t, `{"monthly_token_budget":1000000}`)
	data := object(request("POST", "/api/v1/search/nl-query", body, 200))["data"].(map[string]any)
	if data["total"] != float64(1) || data["confidence"] != float64(1) {
		t.Fatal(data)
	}
	request("POST", "/api/v1/search/suggest-filters", map[string]any{"query_context": "priority"}, 200)
	request("POST", "/api/v1/search/explain-results", map[string]any{"query": "priority"}, 200)
	summary := map[string]any{"work_item_id": h.ItemID}
	request("POST", "/api/v1/ai/summarize", summary, 200)
	if !object(request("POST", "/api/v1/ai/summarize", summary, 200))["cached"].(bool) {
		t.Fatal("summary was not cached")
	}
	chat := object(request("POST", "/api/v1/ai/chat", map[string]any{"project_id": h.ProjectID, "messages": []map[string]string{{"role": "user", "content": "当前事项是什么"}}}, 200))
	if len(chat["citations"].([]any)) != 1 {
		t.Fatal(chat)
	}
	if count := h.count(t, "ai_usage_records", "project_id=$1::uuid AND total_tokens=11", h.ProjectID); count != 4 {
		t.Fatalf("usage rows: %d", count)
	}

	var outsider string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),'outsider','outsider@example.test',true,'member') RETURNING id::text`).Scan(&outsider); err != nil {
		t.Fatal(err)
	}
	token, err := security.IssueToken(h.Server.cfg.JWTSecret, outsider, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	before := calls.Load()
	denied := customFieldsRequest(h, token, "POST", "/api/v1/search/nl-query", body)
	if denied.Code != 403 || calls.Load() != before {
		t.Fatalf("scope check status %d, calls %d before %d", denied.Code, calls.Load(), before)
	}
	for route, spec := range aiAnalysisRoutes {
		t.Run(route, func(t *testing.T) {
			input := map[string]any{"project_id": h.ProjectID}
			switch spec.source {
			case "work_item_id", "target_id", "requirement_id":
				input[spec.source] = h.ItemID
			case "raw_text", "text", "meeting_notes":
				input[spec.source] = "原始输入"
			}
			if route == "meeting-intelligence" {
				input["auto_create"] = true
			}
			request("POST", "/api/v1/ai/"+route, input, 200)
		})
	}
	reportBase := "/api/v1/ai/project-reports"
	projectQuery := "?project_id=" + h.ProjectID
	taskBody := map[string]any{"project_id": h.ProjectID, "report_type": "daily", "date_from": "2026-01-02", "date_to": "2026-01-02"}
	task := object(request("POST", reportBase+"/drafts", taskBody, 202))["task_id"].(string)
	cancelled := object(request("POST", reportBase+"/drafts", taskBody, 202))["task_id"].(string)
	if status := object(request("POST", reportBase+"/drafts/tasks/"+cancelled+"/cancel"+projectQuery, nil, 200))["status"]; status != "cancelled" {
		t.Fatal(status)
	}
	opts := execution.DefaultOptions("ai-core-test")
	opts.Handlers = map[execution.HandlerKey]execution.JobHandler{}
	execution.RegisterProjectReportDraftHandler(opts.Handlers, h.Server.store, settings)
	worker := execution.Worker{Pool: h.Pool, Store: h.Server.store, Options: opts}
	expired := object(request("POST", reportBase+"/drafts", taskBody, 202))["task_id"].(string)
	if _, err := h.Pool.Exec(ctx, `WITH lease AS (UPDATE execution_jobs SET status='running',attempt_count=1,lease_owner='expired',lease_token=gen_random_uuid(),lease_expires_at=now()-interval '1 second' WHERE id=$1::uuid RETURNING id,lease_token) INSERT INTO execution_attempts (id,job_id,attempt,lease_token,status,started_at) SELECT gen_random_uuid(),id,1,lease_token,'running',now()-interval '2 seconds' FROM lease`, expired); err != nil {
		t.Fatal(err)
	}
	if n, err := worker.PollOnce(ctx); n != 1 || err != nil {
		t.Fatalf("worker processed %d: %v", n, err)
	}
	if status := object(request("GET", reportBase+"/drafts/tasks/"+expired+projectQuery, nil, 200))["status"]; status != "queued" {
		t.Fatal(status)
	}
	if count := h.count(t, "execution_attempts", "job_id=$1::uuid AND finished_at IS NOT NULL AND error_code='lease_expired'", expired); count != 1 {
		t.Fatal(count)
	}
	state := object(request("GET", reportBase+"/drafts/tasks/"+task+projectQuery, nil, 200))
	if state["status"] != "succeeded" || state["attempt_count"] != float64(2) {
		t.Fatal(state)
	}
	if count := h.count(t, "ai_usage_records", "job_id=$1::uuid AND feature_id='report.draft'", task); count != 2 {
		t.Fatal(count)
	}
	id := state["draft_id"].(string)
	request("GET", reportBase+"/drafts"+projectQuery, nil, 200)
	request("PUT", reportBase+"/drafts/"+id, map[string]any{"expected_revision": 1, "summary": "更新于 {{period.start}}"}, 200)
	decision := map[string]any{"expected_revision": 2, "decision": "accept", "operation_id": "report-replay"}
	request("POST", reportBase+"/drafts/"+id+"/decision", decision, 200)
	if replay := object(request("POST", reportBase+"/drafts/"+id+"/decision", decision, 200))["replayed"]; replay != true {
		t.Fatal(replay)
	}
	request("GET", reportBase+projectQuery, nil, 200)
	if count := h.count(t, "project_reports", "project_id=$1::uuid", h.ProjectID); count != 1 {
		t.Fatal(count)
	}
	request("GET", "/api/v1/ai/decision-metrics"+projectQuery, nil, 200)

	sdlcBase := "/api/v1/ai-sdlc"
	plan := map[string]any{"project_id": h.ProjectID, "raw_text": "希望提高客户续费率"}
	request("POST", sdlcBase+"/preview?persist=true", plan, 200)
	draft := object(request("POST", sdlcBase+"/drafts", plan, 201))
	draftPath := sdlcBase + "/drafts/" + draft["draft_id"].(string)
	request("GET", draftPath, nil, 200)
	request("GET", sdlcBase+"/drafts"+projectQuery, nil, 200)
	change := map[string]any{"expected_revision": 1, "requirements": draft["requirements"], "test_cases": draft["test_cases"]}
	request("PUT", draftPath, change, 200)
	request("PUT", draftPath, change, 409)
	adopt := map[string]any{"expected_revision": 2, "decision": "accept", "operation_id": "sdlc-replay"}
	receipt := object(request("POST", draftPath+"/adopt", adopt, 200))
	if len(receipt["created_test_case_ids"].([]any)) != 2 || len(receipt["created_work_item_ids"].([]any)) != 4 {
		t.Fatal(receipt)
	}
	request("POST", draftPath+"/adopt", adopt, 200)
	request("POST", sdlcBase+"/apply", plan, 201)
	if count := h.count(t, "test_cases", "project_id=$1::uuid", h.ProjectID); count != 4 {
		t.Fatal(count)
	}
}
