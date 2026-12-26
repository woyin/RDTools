package api

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http/httptest"
	"testing"
	"time"
)

func TestAIGovernancePG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	handler := h.Server.Handler()
	t.Cleanup(func() {
		_, _ = h.Pool.Exec(context.Background(), `DELETE FROM risk_alerts WHERE project_id=$1::uuid`, h.ProjectID)
	})
	if _, err := h.Pool.Exec(context.Background(), `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	do := func(method, path string, body any) *httptest.ResponseRecorder {
		var buf bytes.Buffer
		if body != nil {
			if err := json.NewEncoder(&buf).Encode(body); err != nil {
				t.Fatal(err)
			}
		}
		r := httptest.NewRequest(method, path, &buf)
		r.Header.Set("Authorization", "Bearer "+h.Token)
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}

	// 1. Standard DoD clauses catalog (6 clauses)
	w := do("GET", "/api/v1/ai-governance/dod-clauses", nil)
	if w.Code != 200 {
		t.Fatalf("dod-clauses: %d %s", w.Code, w.Body.String())
	}
	var clauses []map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &clauses); err != nil || len(clauses) != 6 {
		t.Fatalf("expected 6 clauses, got %d err=%v", len(clauses), err)
	}

	wiResp := do("POST", "/api/v1/work-items/", map[string]any{
		"project_id": h.ProjectID,
		"title":      "AI4Coding 治理测试事项",
		"type":       "story",
		"priority":   "high",
	})
	if wiResp.Code != 200 && wiResp.Code != 201 {
		t.Fatalf("create work item: %d %s", wiResp.Code, wiResp.Body.String())
	}
	var wiObj struct{ ID string `json:"id"` }
	_ = json.Unmarshal(wiResp.Body.Bytes(), &wiObj)
	workItemID := wiObj.ID

	// 2. Spec Gate (G1): partial -> not ready; full 5 items -> ready
	w = do("PUT", "/api/v1/ai-governance/work-items/"+workItemID+"/spec-gate", map[string]any{
		"problem_statement": "减少评审积压",
		"ai_involvement":    "assisted",
		"ai_tool_used":      "cursor",
	})
	if w.Code != 200 {
		t.Fatalf("spec-gate partial: %d %s", w.Code, w.Body.String())
	}
	var specResp map[string]any
	_ = json.Unmarshal(w.Body.Bytes(), &specResp)
	if specResp["ready"] != false {
		t.Fatalf("expected ready=false on partial spec, got %v", specResp)
	}

	w = do("PUT", "/api/v1/ai-governance/work-items/"+workItemID+"/spec-gate", map[string]any{
		"problem_statement":   "减少评审积压",
		"acceptance_criteria": "输入PR列表，输出P90与返工率",
		"non_goals":           "不做AI使用率排名",
		"success_metrics":     "30天内至少发生1次DoD拦截",
		"context_links":       []string{"https://wiki.internal/ai-governance"},
		"ai_involvement":      "assisted",
		"confirm":             true,
	})
	if w.Code != 200 {
		t.Fatalf("spec-gate full: %d %s", w.Code, w.Body.String())
	}
	_ = json.Unmarshal(w.Body.Bytes(), &specResp)
	if specResp["ready"] != true {
		t.Fatalf("expected ready=true on full 5-item spec, got %v", specResp)
	}

	// 3. Shared Context CRUD (G1 五同原则)
	w = do("POST", "/api/v1/ai-governance/shared-contexts", map[string]any{
		"project_id": h.ProjectID,
		"title":      "民航运行数据脱敏规范",
		"category":   "constraint",
		"content":    "严禁将旅客PII提交至外部模型",
	})
	if w.Code != 201 {
		t.Fatalf("shared-context create: %d %s", w.Code, w.Body.String())
	}

	// 4. DoD Policy & Independent/Seen-Red enforcement (G2)
	w = do("PUT", "/api/v1/ai-governance/projects/"+h.ProjectID+"/policy", map[string]any{
		"enabled_clauses":          []string{"independent_code_review", "independent_seen_red_test", "contract_verified"},
		"enforce_on_done":          true,
		"max_pending_reviews_warn": 1,
		"max_pending_reviews_crit": 2,
		"rework_rate_warn_pct":     10,
		"rework_rate_crit_pct":     20,
	})
	if w.Code != 200 {
		t.Fatalf("policy upsert: %d %s", w.Code, w.Body.String())
	}

	// Self-review must be rejected with 422
	w = do("PUT", "/api/v1/ai-governance/work-items/"+workItemID+"/dod-checks/independent_code_review", map[string]any{
		"status":      "passed",
		"author_id":   h.UserID,
		"verifier_id": h.UserID,
	})
	if w.Code != 422 {
		t.Fatalf("self-review should fail 422, got %d %s", w.Code, w.Body.String())
	}

	// Evaluate gate before DoD met -> blocked & recorded
	w = do("POST", "/api/v1/ai-governance/work-items/"+workItemID+"/evaluate-gate", map[string]any{
		"target_status": "done",
		"record_event":  true,
	})
	if w.Code != 200 {
		t.Fatalf("evaluate-gate: %d %s", w.Code, w.Body.String())
	}
	var evalResp map[string]any
	_ = json.Unmarshal(w.Body.Bytes(), &evalResp)
	if evalResp["allowed"] != false {
		t.Fatalf("expected gate blocked, got %v", evalResp)
	}

	// 5. PR Review Metrics + 4-Metric Baseline + Alert Sync + Pilot Report (G3)
	now := time.Now().UTC()
	opened1 := now.Add(-10 * time.Hour).Format(time.RFC3339)
	merged1 := now.Add(-2 * time.Hour).Format(time.RFC3339)
	w = do("POST", "/api/v1/ai-governance/projects/"+h.ProjectID+"/pr-metrics", map[string]any{
		"repository_name":  "rdtools",
		"pr_number":        101,
		"state":            "merged",
		"opened_at":        opened1,
		"merged_at":        merged1,
		"lines_changed":    200,
		"rework_lines_14d": 50,
		"ai_assisted":      true,
	})
	if w.Code != 200 && w.Code != 201 {
		t.Fatalf("pr-metric 1: %d %s", w.Code, w.Body.String())
	}
	w = do("POST", "/api/v1/ai-governance/projects/"+h.ProjectID+"/pr-metrics", map[string]any{
		"repository_name": "rdtools",
		"pr_number":       102,
		"state":           "open",
		"opened_at":       opened1,
	})
	if w.Code != 200 && w.Code != 201 {
		t.Fatalf("pr-metric 2: %d %s", w.Code, w.Body.String())
	}

	w = do("GET", "/api/v1/ai-governance/projects/"+h.ProjectID+"/metrics?days=30", nil)
	if w.Code != 200 {
		t.Fatalf("metrics: %d %s", w.Code, w.Body.String())
	}
	var metricsResp map[string]any
	_ = json.Unmarshal(w.Body.Bytes(), &metricsResp)
	if metricsResp["governance_action_occurred"] != true {
		t.Fatalf("expected governance_action_occurred=true, got %v", metricsResp)
	}
	if metricsResp["alert_level"] != "red" {
		t.Fatalf("expected alert_level=red (25%% rework), got %v", metricsResp["alert_level"])
	}

	w = do("POST", "/api/v1/ai-governance/projects/"+h.ProjectID+"/sync-alerts", nil)
	if w.Code != 200 {
		t.Fatalf("sync-alerts: %d %s", w.Code, w.Body.String())
	}

	w = do("GET", "/api/v1/ai-governance/projects/"+h.ProjectID+"/pilot-report?days=30", nil)
	if w.Code != 200 {
		t.Fatalf("pilot-report: %d %s", w.Code, w.Body.String())
	}
}
