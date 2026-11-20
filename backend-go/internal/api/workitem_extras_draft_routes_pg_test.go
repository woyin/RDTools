package api

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

func TestWorkItemExtrasDraftRoutesPG(t *testing.T) {
	h := wikiHarness(t)
	h.Handler = h.Server.Handler()
	ctx := context.Background()
	t.Cleanup(func() {
		for _, query := range []string{
			`DELETE FROM intake_sources WHERE work_item_id IN (SELECT id FROM work_items WHERE project_id=$1::uuid)`,
			`DELETE FROM work_item_links WHERE source_id IN (SELECT id FROM work_items WHERE project_id=$1::uuid)`,
		} {
			if _, err := h.Pool.Exec(ctx, query, h.ProjectID); err != nil {
				t.Error(err)
			}
		}
	})
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET type='requirement' WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	h.setSettings(t, `{"monthly_token_budget":500000}`)
	var outsider string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),'draft-outsider','draft-outsider@example.test',true,'member') RETURNING id::text`).Scan(&outsider); err != nil {
		t.Fatal(err)
	}
	outsiderToken, err := security.IssueToken(h.Server.cfg.JWTSecret, outsider, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	var calls atomic.Int32
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		body, err := io.ReadAll(r.Body)
		if err != nil {
			t.Error(err)
			w.WriteHeader(500)
			return
		}
		text := string(body)
		var answer string
		switch {
		case strings.Contains(text, "返回无效结果"):
			answer = `{"requirements":[]}`
		case strings.Contains(text, "提取 1 至 20 条需求"):
			answer = `{"requirements":[{"title":"批次甲","description":"说明甲"},{"title":"批次乙","description":"说明乙"}]}`
		case strings.Contains(text, "整理来源需求"):
			answer = `{"title":"整理事项","description":"整理说明","type":"task","priority":"medium","clarification_questions":["交付范围？"],"edge_cases":["空输入"],"executable_specs":[{"given_clause":"有输入","when_clause":"整理","then_clause":"输出事项"},{"given_clause":"已有编号","when_clause":"整理","then_clause":"保留编号"},{"given_clause":"重复提交","when_clause":"整理","then_clause":"可以复查"}]}`
		case strings.Contains(text, "可验证的验收清单"):
			answer = `{"items":[{"id":"criterion","text":"可以验证"}]}`
		case strings.Contains(text, "拆分事项"):
			answer = `{"items":[{"id":"first","title":"第一步","type":"subtask","acceptance_criteria":["通过验证"]},{"id":"second","title":"第二步","type":"subtask","depends_on":["first"]}]}`
		case strings.Contains(text, "候选成员和选项分诊"):
			answer = `{"recommendations":[{"user_id":"` + h.UserID + `","score":92,"reason":"熟悉领域"}],"suggested_priority":"medium"}`
		default:
			t.Errorf("unexpected provider request: %s", text)
			w.WriteHeader(502)
			return
		}
		writeJSON(w, 200, map[string]any{"choices": []any{map[string]any{"finish_reason": "stop", "message": map[string]any{"content": answer}}}, "usage": map[string]int{"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}})
	}))
	defer upstream.Close()
	h.Server.cfg.AI = openAISettings("test-key", "gpt-4o-mini", upstream.URL)
	base := "/api/v1/work-items/"
	item := base + h.ItemID + "/ai/"
	intake := base + "intake/drafts"
	draft := base + "ai-drafts/"
	request := func(method, path string, body any, status int) map[string]any {
		t.Helper()
		return wikiObject(t, h, method, path, body, status)
	}
	denied := func(path string, body any) {
		t.Helper()
		w := customFieldsRequest(h, outsiderToken, "POST", path, body)
		if w.Code != 403 && w.Code != 404 {
			t.Fatalf("permission %s: %d %s", path, w.Code, w.Body.String())
		}
	}
	decision := func(revision int, operation string, fields ...string) map[string]any {
		return map[string]any{"decision": "accept", "expected_revision": revision, "operation_id": operation, "selected_fields": append([]string{}, fields...)}
	}
	adopt := func(revision int, operation string) map[string]any {
		return map[string]any{"expected_revision": revision, "operation_id": operation}
	}
	review := func(id, title string) {
		t.Helper()
		request("PUT", intake+"/"+id, map[string]any{"expected_revision": 1, "title": title, "intent_summary": "已审阅说明", "clarification_questions": []any{}, "scope": []string{"验证"}, "non_goals": []any{}, "edge_cases": []any{}, "executable_specs": []any{map[string]any{"then_clause": "结果可核实", "assertion_type": "manual_observation"}}}, 200)
	}
	assertReplay := func(path string, body map[string]any, first map[string]any) {
		t.Helper()
		result := request("POST", path, body, 200)["result"].(map[string]any)
		firstResult := first["result"].(map[string]any)
		if result["replayed"] != true || result["receipt_id"] != firstResult["receipt_id"] {
			t.Fatalf("replay result: %v", result)
		}
	}
	t.Log("decomposition")
	{
		denied(item+"decomposition-drafts", map[string]string{"mode": "children"})
		response := request("POST", item+"decomposition-drafts", map[string]string{"mode": "children"}, 200)
		path := draft + response["id"].(string) + "/decomposition"
		payload := response["payload"].(map[string]any)
		children := payload["items"].([]any)
		children[0].(map[string]any)["title"] = "已审阅第一步"
		request("PUT", path, map[string]any{"expected_revision": 1, "items": children}, 200)
		path += "/decision"
		denied(path, decision(2, "decomp", "first", "second"))
		request("POST", path, decision(1, "decomp", "first", "second"), 409)
		request("POST", path, decision(2, "incomplete", "second"), 422)
		body := decision(2, "decomp", "first", "second")
		first := request("POST", path, body, 200)
		items := first["work_items"].([]any)
		if len(items) != 2 || items[0].(map[string]any)["title"] != "已审阅第一步" {
			t.Fatalf("children: %v", items)
		}
		assertReplay(path, body, first)
		request("POST", path, decision(2, "decomp", "first"), 409)
		if n := h.count(t, "work_item_links", "link_type='blocks'"); n != 1 {
			t.Fatalf("dependencies: %d", n)
		}
		checklist := request("POST", item+"decomposition-drafts", map[string]string{"mode": "acceptance"}, 200)
		checkPath := draft + checklist["id"].(string)
		request("PUT", checkPath+"/acceptance", map[string]any{"expected_revision": 1, "items": []any{map[string]string{"id": "criterion", "text": "已审阅验收条件"}}}, 200)
		request("POST", checkPath+"/decomposition/decision", decision(2, "checklist", "criterion"), 200)
	}
	t.Log("triage")
	{
		denied(item+"triage-drafts", nil)
		response := request("POST", item+"triage-drafts", nil, 200)
		path := draft + response["id"].(string) + "/triage"
		request("PUT", path, map[string]any{"expected_revision": 1, "priority": "low", "owner_id": h.UserID}, 200)
		body := decision(2, "triage", "priority", "owner_id")
		denied(path+"/decision", body)
		request("POST", path+"/decision", decision(1, "triage", "priority"), 409)
		first := request("POST", path+"/decision", body, 200)
		workItem := first["work_item"].(map[string]any)
		if workItem["priority"] != "low" || workItem["owner_id"] != h.UserID {
			t.Fatalf("triage: %v", workItem)
		}
		assertReplay(path+"/decision", body, first)
		response = request("POST", item+"triage-drafts", nil, 200)
		path = draft + response["id"].(string) + "/triage/decision"
		rejection := map[string]any{"decision": "reject", "expected_revision": 1, "operation_id": "reject", "note": "不采纳", "selected_fields": []string{"priority"}}
		first = request("POST", path, rejection, 200)
		assertReplay(path, rejection, first)
	}
	source := map[string]any{"project_id": h.ProjectID, "raw_text": "原始来源", "source_type": "meeting_note"}
	t.Log("single intake")
	{
		denied(intake, source)
		generated := request("POST", intake, source, 201)
		id := generated["id"].(string)
		path := intake + "/" + id + "/adopt"
		request("POST", path, adopt(1, "single"), 409)
		review(id, "已审阅单条")
		denied(path, adopt(2, "single"))
		request("POST", path, adopt(1, "single"), 409)
		accepted := request("POST", path, adopt(2, "single"), 200)
		replay := request("POST", path, adopt(2, "single"), 200)
		request("POST", path, adopt(1, "single"), 409)
		if accepted["id"] != replay["id"] || accepted["title"] != "已审阅单条" {
			t.Fatalf("intake: %v %v", accepted, replay)
		}
		if n := h.count(t, "intake_sources", "work_item_id=$1::uuid AND source_type='meeting_note' AND raw_text='原始来源'", accepted["id"]); n != 1 {
			t.Fatalf("provenance: %d", n)
		}
		if n := h.count(t, "executable_specs", "work_item_id=$1::uuid", accepted["id"]); n != 1 {
			t.Fatalf("specs: %d", n)
		}
	}
	t.Log("batch intake")
	{
		denied(intake+"/batch", source)
		request("POST", intake+"/batch", map[string]any{"project_id": h.ProjectID, "raw_text": "返回无效结果"}, 502)
		w := h.do(t, "POST", intake+"/batch", source)
		var drafts []refinementDraftResponse
		if w.Code != 201 || json.Unmarshal(w.Body.Bytes(), &drafts) != nil || len(drafts) != 2 {
			t.Fatalf("batch generation: %d %s", w.Code, w.Body.String())
		}
		review(drafts[0].ID, "已审阅甲")
		items := []map[string]any{adopt(2, "batch1"), adopt(2, "batch2")}
		for i := range items {
			items[i]["draft_id"] = drafts[i].ID
		}
		body := map[string]any{"items": items}
		path := intake + "/batch/adopt"
		denied(path, body)
		request("POST", path, body, 409)
		if n := h.count(t, "ai_draft_adoptions", "draft_id=$1::uuid", drafts[0].ID); n != 0 {
			t.Fatalf("batch receipt survived rollback: %d", n)
		}
		review(drafts[1].ID, "已审阅乙")
		var reference []workItemResponse
		for i := 0; i < 2; i++ {
			w = h.do(t, "POST", path, body)
			var items []workItemResponse
			if w.Code != 200 || json.Unmarshal(w.Body.Bytes(), &items) != nil || len(items) != 2 || items[0].Title != "已审阅甲" || items[1].Title != "已审阅乙" {
				t.Fatalf("batch adoption: %d %s", w.Code, w.Body.String())
			}
			if i == 0 {
				reference = items
			} else if reference[0].ID != items[0].ID || reference[1].ID != items[1].ID {
				t.Fatalf("batch replay returned different work items")
			}
		}
	}
	t.Log("source revision and generation gates")
	sourceDraft := request("POST", intake, map[string]any{"project_id": h.ProjectID, "raw_text": "补充来源", "source_work_item_id": h.ItemID}, 201)
	sourceID := sourceDraft["id"].(string)
	review(sourceID, "已审阅来源事项")
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET revision=revision+1 WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	request("POST", intake+"/"+sourceID+"/adopt", adopt(2, "stale-source"), 409)
	if n := h.count(t, "ai_drafts", "id=$1::uuid AND status='pending' AND revision=2", sourceID); n != 1 {
		t.Fatal("failed source CAS changed the draft")
	}
	h.setSettings(t, `{"enabled_features":{"requirement.create":false},"monthly_token_budget":500000}`)
	request("POST", intake, source, 403)
	h.setSettings(t, `{"monthly_token_budget":1}`)
	request("POST", intake+"/batch", source, 429)
	if calls.Load() != 8 {
		t.Errorf("provider calls: got %d want 8", calls.Load())
	}
	for table, where := range map[string]string{"ai_draft_adoptions": "request_hash IS NOT NULL", "ai_decision_events": "subject_type='ai_draft'", "audit_logs": "action='ai_draft.decision'"} {
		if n := h.count(t, table, where); n != 7 {
			t.Errorf("%s: got %d want 7", table, n)
		}
	}
	if n := h.count(t, "ai_usage_records", "outcome_status='success' AND total_tokens=30"); n != 7 {
		t.Errorf("successful usage records: got %d want 7", n)
	}
	if n := h.count(t, "ai_budget_reservations", "status='settled' AND settled_tokens=30"); n != 8 {
		t.Errorf("settled reservations: got %d want 8", n)
	}
}
