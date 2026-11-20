package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestWorkItemExtrasCombinedMux(t *testing.T) {
	server := &Server{}
	handler := server.Handler()
	routes := []struct {
		method, path string
		status       int
	}{
		{"GET", "/api/v1/work-items/by-key/specs", 401},
		{"GET", "/api/v1/work-items/item/specs", 401},
		{"PUT", "/api/v1/work-items/item/specs", 401},
		{"POST", "/api/v1/work-items/item/specs/rule/verification", 401},
		{"GET", "/api/v1/work-items/item/children", 401},
		{"GET", "/api/v1/work-items/item/tree", 401},
		{"GET", "/api/v1/work-items/item/coding-agent-runs", 401},
		{"GET", "/api/v1/work-items/item/links", 401},
		{"POST", "/api/v1/work-items/item/links", 401},
		{"DELETE", "/api/v1/work-items/item/links/link", 401},
		{"PUT", "/api/v1/work-items/bulk/status", 401},
		{"POST", "/api/v1/work-items/bulk/edit", 401},
		{"POST", "/api/v1/work-items/bulk", 401},
		{"POST", "/api/v1/work-items/import", 401},
		{"POST", "/api/v1/work-items/intake", 401},
		{"POST", "/api/v1/work-items/intake/preview", 401},
		{"POST", "/api/v1/work-items/item/ai/decomposition-drafts", 401},
		{"POST", "/api/v1/work-items/item/ai/triage-drafts", 401},
		{"POST", "/api/v1/work-items/ai-drafts/draft/decomposition/decision", 401},
		{"POST", "/api/v1/work-items/ai-drafts/draft/triage/decision", 401},
		{"POST", "/api/v1/work-items/intake/drafts", 401},
		{"POST", "/api/v1/work-items/intake/drafts/batch", 401},
		{"POST", "/api/v1/work-items/intake/drafts/batch/adopt", 401},
		{"POST", "/api/v1/work-items/intake/drafts/draft/adopt", 401},
		{"GET", "/api/v1/work-items/intake/drafts", 401},
		{"GET", "/api/v1/work-items/intake/drafts/draft", 401},
		{"PUT", "/api/v1/work-items/intake/drafts/draft", 401},
		{"PUT", "/api/v1/work-items/ai-drafts/draft/acceptance", 401},
		{"PUT", "/api/v1/work-items/ai-drafts/draft/triage", 401},
		{"PUT", "/api/v1/work-items/ai-drafts/draft/decomposition", 401},
	}
	for _, route := range routes {
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, httptest.NewRequest(route.method, route.path, nil))
		if w.Code != route.status {
			t.Errorf("%s %s: got %d want %d, %s", route.method, route.path, w.Code, route.status, w.Body.String())
		}
	}
}

func TestWorkItemExtrasHTTPPG(t *testing.T) {
	h := wikiHarness(t)
	h.Handler = h.Server.Handler()
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM watches WHERE user_id=$1::uuid`, h.UserID); err != nil {
			t.Error(err)
		}
		for _, query := range []string{`DELETE FROM intake_sources WHERE work_item_id IN (SELECT id FROM work_items WHERE project_id=$1::uuid)`, `DELETE FROM activity_logs WHERE project_id=$1::uuid`} {
			if _, err := h.Pool.Exec(context.Background(), query, h.ProjectID); err != nil {
				t.Error(err)
			}
		}
	})
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, 200, map[string]any{"choices": []any{map[string]any{"finish_reason": "stop", "message": map[string]any{"content": `{"clarifications":[],"completeness_score":0.8}`}}}})
	}))
	t.Cleanup(upstream.Close)
	h.Server.cfg.AI = openAISettings("test-key", "gpt-4o-mini", upstream.URL)
	base := "/api/v1/work-items/"
	intake := map[string]any{"project_id": h.ProjectID, "raw_text": "待整理事项"}
	wikiObject(t, h, "POST", base+"intake/preview", intake, 200)
	wikiObject(t, h, "POST", base+"intake", intake, 201)
	var draftID string
	if err := h.Pool.QueryRow(context.Background(), `INSERT INTO ai_drafts(id,project_id,kind,created_by,payload_schema_version,payload,revision,prompt_version,status) VALUES(gen_random_uuid(),$1::uuid,'intake',$2::uuid,2,'{"raw_text":"来源","title":"初稿"}'::json,1,'po-agent-v2','pending') RETURNING id::text`, h.ProjectID, h.UserID).Scan(&draftID); err != nil {
		t.Fatal(err)
	}
	list := customFieldsRequest(h, h.Token, "GET", base+"intake/drafts?project_id="+h.ProjectID, nil)
	var drafts []refinementDraftResponse
	if err := json.Unmarshal(list.Body.Bytes(), &drafts); list.Code != 200 || err != nil || len(drafts) != 1 || drafts[0].ID != draftID {
		t.Fatalf("draft list: %d %s", list.Code, list.Body.String())
	}
	draftPath := base + "intake/drafts/" + draftID
	wikiObject(t, h, "GET", draftPath, nil, 200)
	review := map[string]any{"expected_revision": 1, "title": "已审阅", "intent_summary": "摘要", "clarification_questions": []any{}, "scope": []any{}, "non_goals": []any{}, "edge_cases": []any{}, "executable_specs": []any{}}
	reviewed := wikiObject(t, h, "PUT", draftPath, review, 200)
	if reviewed["revision"] != float64(2) || reviewed["payload"].(map[string]any)["raw_text"] != "来源" {
		t.Fatalf("draft review: %v", reviewed)
	}
	wikiObject(t, h, "PUT", draftPath, review, 409)
	var acceptanceID string
	if err := h.Pool.QueryRow(context.Background(), `INSERT INTO ai_drafts(id,project_id,kind,created_by,payload_schema_version,payload,revision,prompt_version,status) VALUES(gen_random_uuid(),$1::uuid,'work_item_decomposition',$2::uuid,1,'{"mode":"acceptance","items":[]}'::json,1,'requirement.acceptance-items.v1','pending') RETURNING id::text`, h.ProjectID, h.UserID).Scan(&acceptanceID); err != nil {
		t.Fatal(err)
	}
	acceptancePath := base + "ai-drafts/" + acceptanceID + "/acceptance"
	acceptanceBody := map[string]any{"expected_revision": 1, "items": []map[string]string{{"id": "a1", "text": "结果可验证"}}}
	acceptance := wikiObject(t, h, "PUT", acceptancePath, acceptanceBody, 200)
	if acceptance["revision"] != float64(2) {
		t.Fatalf("acceptance: %v", acceptance)
	}
	wikiObject(t, h, "PUT", acceptancePath, acceptanceBody, 409)
	var triageID string
	if err := h.Pool.QueryRow(context.Background(), `INSERT INTO ai_drafts(id,project_id,kind,created_by,payload_schema_version,payload,revision,prompt_version,status) VALUES(gen_random_uuid(),$1::uuid,'work_item_triage',$2::uuid,1,json_build_object('recommendations',json_build_array(json_build_object('user_id',$2::text)),'suggestions',json_build_object('owner_id',json_build_object('reason','保留理由'))),1,'work-item-triage.v2','pending') RETURNING id::text`, h.ProjectID, h.UserID).Scan(&triageID); err != nil {
		t.Fatal(err)
	}
	triagePath := base + "ai-drafts/" + triageID + "/triage"
	triage := wikiObject(t, h, "PUT", triagePath, map[string]any{"expected_revision": 1, "owner_id": h.UserID, "priority": "high"}, 200)
	choice := triage["payload"].(map[string]any)["suggestions"].(map[string]any)["owner_id"].(map[string]any)
	if choice["reason"] != "保留理由" || choice["value"] != h.UserID {
		t.Fatalf("triage review: %v", triage)
	}
	wikiObject(t, h, "PUT", triagePath, map[string]any{"expected_revision": 2, "owner_id": h.ProjectID}, 422)
	var decompositionID string
	if err := h.Pool.QueryRow(context.Background(), `INSERT INTO ai_drafts(id,project_id,kind,created_by,payload_schema_version,payload,revision,prompt_version,status,source_ref) VALUES(gen_random_uuid(),$1::uuid,'work_item_decomposition',$2::uuid,1,'{"mode":"children","items":[]}'::json,1,'requirement.decompose.v1','pending',$3) RETURNING id::text`, h.ProjectID, h.UserID, "work_item:"+h.ItemID).Scan(&decompositionID); err != nil {
		t.Fatal(err)
	}
	decompositionPath := base + "ai-drafts/" + decompositionID + "/decomposition"
	child := map[string]any{"id": "c1", "title": "有效子项", "type": "subtask", "depends_on": []string{"c1"}}
	decompositionBody := map[string]any{"expected_revision": 1, "items": []map[string]any{child}}
	wikiObject(t, h, "PUT", decompositionPath, decompositionBody, 422)
	delete(child, "depends_on")
	decomposition := wikiObject(t, h, "PUT", decompositionPath, decompositionBody, 200)
	if decomposition["revision"] != float64(2) {
		t.Fatalf("decomposition: %v", decomposition)
	}
	path := base + h.ItemID
	before := wikiObject(t, h, "GET", path+"/specs", nil, 200)
	body := map[string]any{"expected_work_item_revision": before["work_item_revision"], "expected_rule_set_hash": before["rule_set_hash"], "operation_id": "replace-http", "specs": []map[string]any{{"then_clause": "结果已确认"}}}
	updated := wikiObject(t, h, "PUT", path+"/specs", body, 200)
	rule := updated["specs"].([]any)[0].(map[string]any)["rule_id"].(string)
	wikiObject(t, h, "POST", path+"/specs/"+rule+"/verification", map[string]any{"expected_work_item_revision": updated["work_item_revision"], "expected_rule_set_hash": updated["rule_set_hash"], "operation_id": "verify-http", "passed": true}, 200)
	edit := map[string]any{"ids": []string{h.ItemID}, "priority": "low", "labels_add": []string{"迁移"}}
	response := customFieldsRequest(h, h.Token, "POST", base+"bulk/edit", edit)
	var items []workItemResponse
	if err := json.Unmarshal(response.Body.Bytes(), &items); response.Code != 200 || err != nil || len(items) != 1 || items[0].Priority != "low" {
		t.Fatalf("bulk edit: %d %s", response.Code, response.Body.String())
	}
	response = customFieldsRequest(h, h.Token, "PUT", base+"bulk/status", map[string]any{"ids": []string{h.ItemID}, "status": "needs_review"})
	if response.Code != http.StatusOK {
		t.Fatalf("bulk status: %d %s", response.Code, response.Body.String())
	}
	imported := wikiObject(t, h, "POST", base+"import", map[string]any{"project_id": h.ProjectID, "items": []map[string]string{{"raw_text": "  来源标题\n说明  ", "source_reference": "ref"}, {"raw_text": "  "}}}, 200)
	if len(imported["created"].([]any)) != 1 || len(imported["failed"].([]any)) != 1 {
		t.Fatalf("import: %v", imported)
	}
	legacy := wikiObject(t, h, "POST", base+"bulk", map[string]any{"project_id": h.ProjectID, "create": []map[string]string{{"title": "批量事项"}}}, 200)
	id := legacy["created"].([]any)[0].(map[string]any)["id"].(string)
	deleted := wikiObject(t, h, "POST", base+"bulk", map[string]any{"delete": []map[string]string{{"id": id}}}, 200)
	if len(deleted["deleted"].([]any)) != 1 {
		t.Fatalf("delete: %v", deleted)
	}
}
