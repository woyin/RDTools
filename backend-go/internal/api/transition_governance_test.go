package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestTransitionGovernancePG(t *testing.T) {
	h := testingIsolatedHarness(t)
	h.Handler = h.Server.Handler()
	do := func(method, path string, body any) *httptest.ResponseRecorder {
		return customFieldsRequest(h, h.Token, method, path, body)
	}
	status := func() string {
		t.Helper()
		w := do("GET", "/api/v1/work-items/"+h.ItemID, nil)
		customFieldsStatus(t, w, http.StatusOK)
		var out struct {
			Status string `json:"status"`
		}
		if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
			t.Fatal(err)
		}
		return out.Status
	}
	type gateEvent struct {
		GateType       string   `json:"gate_type"`
		Outcome        string   `json:"outcome"`
		MissingClauses []string `json:"missing_clauses"`
		TargetStatus   string   `json:"target_status"`
	}
	events := func() []gateEvent {
		t.Helper()
		w := do("GET", "/api/v1/ai-governance/projects/"+h.ProjectID+"/gate-events", nil)
		customFieldsStatus(t, w, http.StatusOK)
		var out []gateEvent
		if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
			t.Fatal(err)
		}
		return out
	}
	hasBlocked := func(gateType, target, missing string) bool {
		t.Helper()
		for _, event := range events() {
			if event.GateType != gateType || event.Outcome != "blocked" || event.TargetStatus != target {
				continue
			}
			for _, clause := range event.MissingClauses {
				if clause == missing {
					return true
				}
			}
		}
		return false
	}
	failEvent := func(gateType, target, missing string) {
		t.Helper()
		encoded, _ := json.Marshal(events())
		t.Fatalf("missing blocked %s event target=%s missing=%s; events=%s", gateType, target, missing, encoded)
	}

	w := do("PUT", "/api/v1/ai-governance/projects/"+h.ProjectID+"/policy", map[string]any{
		"enabled_clauses":            []string{"contract_verified"},
		"enforce_on_done":            true,
		"require_spec_gate_on_start": true,
	})
	customFieldsStatus(t, w, http.StatusOK)
	if got := status(); got != "needs_triage" {
		t.Fatalf("initial status=%q", got)
	}

	// Missing spec gate blocks starting with 409 and leaves status untouched.
	w = do("PATCH", "/api/v1/work-items/"+h.ItemID+"/status", map[string]any{"status": "in_progress"})
	customFieldsStatus(t, w, http.StatusConflict)
	var conflict struct {
		Code    string   `json:"code"`
		Missing []string `json:"missing_clauses"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &conflict); err != nil || conflict.Code != "spec_gate" || len(conflict.Missing) != 5 {
		t.Fatalf("missing gate details: %s", w.Body.String())
	}
	if got := status(); got != "needs_triage" {
		t.Fatalf("status after spec block=%q want needs_triage", got)
	}
	if !hasBlocked("spec_gate", "in_progress", "problem_statement") {
		failEvent("spec_gate", "in_progress", "problem_statement")
	}

	w = do("PUT", "/api/v1/work-items/"+h.ItemID, map[string]any{"status": "in_progress", "title": "must roll back"})
	customFieldsStatus(t, w, http.StatusConflict)
	w = do("POST", "/api/v1/work-items/", map[string]any{"title": "unverified", "type": "task", "project_id": h.ProjectID, "status": "done"})
	customFieldsStatus(t, w, http.StatusConflict)

	// Completing the spec gate allows starting.
	w = do("PUT", "/api/v1/ai-governance/work-items/"+h.ItemID+"/spec-gate", map[string]any{
		"problem_statement":   "治理流转",
		"acceptance_criteria": "缺规格与缺DoD均被409拦截",
		"non_goals":           "不改实现",
		"success_metrics":     "状态保持不变且记录拦截事件",
		"context_links":       []string{"https://wiki.internal/transition-governance"},
		"confirm":             true,
	})
	customFieldsStatus(t, w, http.StatusOK)
	w = do("PATCH", "/api/v1/work-items/"+h.ItemID+"/status", map[string]any{"status": "in_progress"})
	customFieldsStatus(t, w, http.StatusOK)
	if got := status(); got != "in_progress" {
		t.Fatalf("status after start=%q want in_progress", got)
	}
	w = do("PATCH", "/api/v1/work-items/"+h.ItemID+"/status", map[string]any{"status": "needs_validation"})
	customFieldsStatus(t, w, http.StatusOK)

	// Missing DoD blocks completing with 409 and leaves status untouched.
	w = do("PATCH", "/api/v1/work-items/"+h.ItemID+"/status", map[string]any{"status": "done"})
	customFieldsStatus(t, w, http.StatusConflict)
	if got := status(); got != "needs_validation" {
		t.Fatalf("status after DoD block=%q want needs_validation", got)
	}
	if !hasBlocked("dod_gate", "done", "contract_verified") {
		failEvent("dod_gate", "done", "contract_verified")
	}
	w = do("PUT", "/api/v1/ai-governance/work-items/"+h.ItemID+"/dod-checks/contract_verified", map[string]any{"status": "passed"})
	customFieldsStatus(t, w, http.StatusOK)
	w = do("PUT", "/api/v1/work-items/"+h.ItemID, map[string]any{"status": "done"})
	customFieldsStatus(t, w, http.StatusOK)
	if got := status(); got != "done" {
		t.Fatalf("status after evidence=%q", got)
	}
	passed := map[string]int{}
	for _, event := range events() {
		if event.Outcome == "passed" {
			passed[event.GateType]++
		}
	}
	if passed["spec_gate"] != 1 || passed["dod_gate"] != 1 {
		t.Fatalf("unexpected successful gate events: %v", passed)
	}
}
