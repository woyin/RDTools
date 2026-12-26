package api

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/security"
)

type e12Upstream struct {
	mu       sync.Mutex
	calls    int
	lastBody string
	mode     string
	content  string
	status   int
}

func (u *e12Upstream) handler(w http.ResponseWriter, r *http.Request) {
	body, _ := io.ReadAll(r.Body)
	u.mu.Lock()
	u.calls++
	u.lastBody = string(body)
	mode, content, status := u.mode, u.content, u.status
	u.mu.Unlock()
	if status != 0 {
		w.WriteHeader(status)
		return
	}
	if mode == "invalid" {
		content = "not-json"
	}
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]any{
		"id": "e12-call",
		"choices": []any{map[string]any{
			"message":       map[string]string{"content": content},
			"finish_reason": "stop",
		}},
		"usage": map[string]int{"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
	})
}

func (u *e12Upstream) snapshot() (int, string) {
	u.mu.Lock()
	defer u.mu.Unlock()
	return u.calls, u.lastBody
}

func e12Request(h *aiHarness, token string, body any) *httptest.ResponseRecorder {
	raw, _ := json.Marshal(body)
	r := httptest.NewRequest("POST", "/api/v1/ai-governance/work-items/"+h.ItemID+"/coding-review", strings.NewReader(string(raw)))
	r.Header.Set("Content-Type", "application/json")
	if token != "" {
		r.Header.Set("Authorization", "Bearer "+token)
	}
	w := httptest.NewRecorder()
	h.Handler.ServeHTTP(w, r)
	return w
}

func TestE12CodingReviewPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	upstream := &e12Upstream{}
	server := httptest.NewServer(http.HandlerFunc(upstream.handler))
	defer server.Close()
	h.Server.cfg.AI = openAISettings("test-key", "gpt-4o-mini", server.URL)
	h.Handler = h.Server.Handler()
	ctx := context.Background()

	const secretValue = "E12_SECRET_VALUE_918273"
	const awsKey = "AKIAABCDEFGHIJKLMNOP"
	if _, err := h.Pool.Exec(ctx, "UPDATE work_items SET acceptance_criteria=$2 WHERE id=$1::uuid", h.ItemID, "验收标准：返回结构化评审且不改写 DoD password="+secretValue); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_spec_gates
		(work_item_id, project_id, problem_statement, acceptance_criteria, non_goals, success_metrics, context_links, ai_involvement, ai_tool_used)
		VALUES ($1::uuid, $2::uuid, 'E12 规格问题说明', 'E12 验收条件', '不写 DoD', '有明确发现', '[]'::jsonb, 'assisted', 'pi')`,
		h.ItemID, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_acceptance_evidence
		(id, project_id, work_item_id, kind, test_name, test_status, note, fingerprint, work_item_revision, created_by)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'test_result', 'TestE12Evidence', 'passed', 'E12 证据说明', $3, 1, $4::uuid)`,
		h.ProjectID, h.ItemID, "e12-"+harnessSuffix(t), h.UserID); err != nil {
		t.Fatal(err)
	}
	var beforeDoD int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM work_item_dod_checks WHERE work_item_id=$1::uuid`, h.ItemID).Scan(&beforeDoD); err != nil {
		t.Fatal(err)
	}

	var outsider string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role)
		VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"e12-out-"+harnessSuffix(t), "e12-out-"+harnessSuffix(t)+"@example.test").Scan(&outsider); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _, _ = h.Pool.Exec(context.Background(), `DELETE FROM users WHERE id=$1::uuid`, outsider) })
	outsiderToken, err := security.IssueToken("ai-draft-test-secret", outsider, 0, 60)
	if err != nil {
		t.Fatal(err)
	}

	diff := "diff --git a/x.go b/x.go\n+func login() { password=" + secretValue + "; key=" + awsKey + " }\n"
	validContent := `{"summary":"发现一个风险 password=E12_SECRET_VALUE_918273","requirement_coverage":[{"requirement":"返回结构化评审","status":"partial","evidence":"仅有部分代码","notes":"缺少测试"}],"code_risks":[{"severity":"high","title":"硬编码密码","description":"代码包含敏感凭据","file":"x.go","recommendation":"改为环境变量"}],"test_gaps":[{"severity":"medium","title":"缺少登录测试","description":"没有覆盖失败路径","suggested_test":"TestLoginFails"}]}`
	upstream.content = validContent

	if w := e12Request(h, "", map[string]any{"diff": diff}); w.Code != http.StatusUnauthorized {
		t.Fatalf("unauthenticated status=%d body=%s", w.Code, w.Body.String())
	}
	if w := e12Request(h, outsiderToken, map[string]any{"diff": diff}); w.Code != http.StatusForbidden && w.Code != http.StatusNotFound {
		t.Fatalf("outsider status=%d body=%s", w.Code, w.Body.String())
	}
	for name, body := range map[string]any{
		"missing diff": map[string]any{},
		"unknown":      map[string]any{"diff": diff, "extra": true},
		"too large":    map[string]any{"diff": strings.Repeat("a", 32001)},
	} {
		if w := e12Request(h, h.Token, body); w.Code != http.StatusUnprocessableEntity {
			t.Fatalf("%s status=%d body=%s", name, w.Code, w.Body.String())
		}
	}
	if calls, _ := upstream.snapshot(); calls != 0 {
		t.Fatalf("validation reached provider: %d", calls)
	}

	h.setSettings(t, `{"enabled_features":{"assistant":false}}`)
	if w := e12Request(h, h.Token, map[string]any{"diff": diff}); w.Code != http.StatusForbidden {
		t.Fatalf("disabled feature status=%d body=%s", w.Code, w.Body.String())
	}
	h.setSettings(t, `{"monthly_token_budget":1}`)
	if w := e12Request(h, h.Token, map[string]any{"diff": diff}); w.Code != http.StatusTooManyRequests {
		t.Fatalf("budget status=%d body=%s", w.Code, w.Body.String())
	}
	if calls, _ := upstream.snapshot(); calls != 0 {
		t.Fatalf("gated call reached provider: %d", calls)
	}

	h.setSettings(t, `{"monthly_token_budget":1000000}`)
	upstream.mode = "invalid"
	if w := e12Request(h, h.Token, map[string]any{"diff": diff}); w.Code != http.StatusBadGateway || !strings.Contains(w.Body.String(), "ai_invalid_draft_response") {
		t.Fatalf("invalid model status=%d body=%s", w.Code, w.Body.String())
	}
	upstream.mode = ""
	w := e12Request(h, h.Token, map[string]any{"diff": diff})
	if w.Code != http.StatusOK {
		t.Fatalf("review status=%d body=%s", w.Code, w.Body.String())
	}
	bodyText := w.Body.String()
	for _, secret := range []string{secretValue, awsKey} {
		if strings.Contains(bodyText, secret) {
			t.Fatalf("response leaked %q: %s", secret, bodyText)
		}
	}
	var result map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	if result["work_item_id"] != h.ItemID || result["advisory_only"] != true {
		t.Fatalf("unexpected metadata: %v", result)
	}
	if len(result["requirement_coverage"].([]any)) != 1 || len(result["code_risks"].([]any)) != 1 || len(result["test_gaps"].([]any)) != 1 {
		t.Fatalf("missing structured sections: %v", result)
	}
	if result["summary"] == "" || strings.Contains(result["summary"].(string), "E12_SECRET_VALUE_918273") {
		t.Fatalf("summary not redacted: %v", result["summary"])
	}
	calls, sent := upstream.snapshot()
	if calls != 2 {
		t.Fatalf("expected 2 model calls, got %d", calls)
	}
	for _, secret := range []string{secretValue, awsKey} {
		if strings.Contains(sent, secret) {
			t.Fatalf("model request leaked %q", secret)
		}
	}
	for _, wanted := range []string{"E12 规格问题说明", "E12 验收条件", "E12 证据说明", "diff --git"} {
		if !strings.Contains(sent, wanted) {
			t.Fatalf("model request missing context %q: %s", wanted, sent)
		}
	}
	var afterDoD, gateEvents, usageRows int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM work_item_dod_checks WHERE work_item_id=$1::uuid`, h.ItemID).Scan(&afterDoD); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM dod_gate_events WHERE work_item_id=$1::uuid`, h.ItemID).Scan(&gateEvents); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM ai_usage_records WHERE project_id=$1::uuid AND task_type='coding_review'`, h.ProjectID).Scan(&usageRows); err != nil {
		t.Fatal(err)
	}
	if afterDoD != beforeDoD || gateEvents != 0 {
		t.Fatalf("review wrote DoD/gate state: dod %d->%d events=%d", beforeDoD, afterDoD, gateEvents)
	}
	if usageRows != 2 {
		t.Fatalf("usage rows=%d want 2", usageRows)
	}

	upstream.status = http.StatusInternalServerError
	if w := e12Request(h, h.Token, map[string]any{"diff": diff}); w.Code != http.StatusBadGateway {
		t.Fatalf("upstream failure status=%d body=%s", w.Code, w.Body.String())
	}
}

func TestE12CodingReviewProjectlessPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	upstream := &e12Upstream{content: `{"summary":"x","requirement_coverage":[],"code_risks":[],"test_gaps":[]}`}
	server := httptest.NewServer(http.HandlerFunc(upstream.handler))
	defer server.Close()
	h.Server.cfg.AI = config.AISettings{
		DefaultProvider:     "openai",
		DraftTimeoutSeconds: 30,
		Providers:           map[string]config.AIProviderSettings{"openai": {APIKey: "k", Model: "gpt-4o-mini", APIBase: server.URL}},
	}
	h.Handler = h.Server.Handler()
	var projectless string
	if err := h.Pool.QueryRow(context.Background(), `INSERT INTO work_items
		(id, title, type, status, priority, clarification_questions, reporter_id)
		VALUES (gen_random_uuid(), 'E12 projectless', 'task', 'needs_triage', 'high', '[]'::json, $1::uuid) RETURNING id::text`, h.UserID).Scan(&projectless); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = h.Pool.Exec(context.Background(), `DELETE FROM work_items WHERE id=$1::uuid`, projectless)
	})
	raw, _ := json.Marshal(map[string]any{"diff": "+hello"})
	r := httptest.NewRequest("POST", "/api/v1/ai-governance/work-items/"+projectless+"/coding-review", strings.NewReader(string(raw)))
	r.Header.Set("Authorization", "Bearer "+h.Token)
	w := httptest.NewRecorder()
	h.Handler.ServeHTTP(w, r)
	if w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("projectless status=%d body=%s", w.Code, w.Body.String())
	}
	if calls, _ := upstream.snapshot(); calls != 0 {
		t.Fatalf("projectless reached provider: %d", calls)
	}
}
