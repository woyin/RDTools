package api

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/execution"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"github.com/woyin/RDTools/backend-go/internal/security"
)

func aiFinOpsHTTPMux(s *Server) *http.ServeMux {
	mux := http.NewServeMux()
	s.RegisterAIFinOpsRoutes(mux)
	return mux
}

func TestAIFinOpsHTTPPG(t *testing.T) {
	h := newAICorePG(t, openAISettings("", "", ""))
	h.Handler = aiFinOpsHTTPMux(h.Server)
	ctx := context.Background()
	today := time.Now().UTC().Format(time.DateOnly)
	do := func(token, method, path string, body any) *httptest.ResponseRecorder {
		return customFieldsRequest(h, token, method, path, body)
	}
	decode := func(w *httptest.ResponseRecorder) map[string]any {
		t.Helper()
		out := map[string]any{}
		if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
			t.Fatalf("decode %s: %v", w.Body.String(), err)
		}
		return out
	}

	// Seed a fully measured usage row (cost 2.5) so the report is "known".
	if _, err := h.Pool.Exec(ctx, `INSERT INTO ai_usage_records(id,call_id,project_id,task_type,provider,model,prompt_version,total_tokens,cost_usd,measurement_status,allocation_status,outcome_status) VALUES(gen_random_uuid(),'finops-http-1',$1::uuid,'report.draft','openai','gpt-4o-mini','v1',1000,2.5,'measured','allocated','success')`, h.ProjectID); err != nil {
		t.Fatal(err)
	}

	// Effort inputs: one manual on the work item, one rework.
	first := decode(do(h.Token, "POST", "/api/v1/projects/"+h.ProjectID+"/ai-effort-inputs", map[string]any{
		"work_item_id": h.ItemID, "hours": 4, "occurred_on": today, "note": "初版",
	}))
	if first["id"] == nil || first["source"] != "manual" || first["hours"] != float64(4) {
		t.Fatalf("create effort: %v", first)
	}
	rework := do(h.Token, "POST", "/api/v1/projects/"+h.ProjectID+"/ai-effort-inputs", map[string]any{
		"hours": 2, "occurred_on": today, "source": "rework",
	})
	if rework.Code != 201 {
		t.Fatalf("create rework: %d %s", rework.Code, rework.Body.String())
	}

	// Validation branches.
	for name, body := range map[string]map[string]any{
		"zero hours":     {"hours": 0, "occurred_on": today},
		"too many hours": {"hours": 1001, "occurred_on": today},
		"bad date":       {"hours": 1, "occurred_on": "2026/12/01"},
		"missing hours":  {"occurred_on": today},
		"unknown field":  {"hours": 1, "occurred_on": today, "bogus": true},
	} {
		if w := do(h.Token, "POST", "/api/v1/projects/"+h.ProjectID+"/ai-effort-inputs", body); w.Code != 422 {
			t.Fatalf("%s: got %d %s", name, w.Code, w.Body.String())
		}
	}
	if w := do(h.Token, "GET", "/api/v1/projects/"+h.ProjectID+"/ai-effort-inputs?limit=201", nil); w.Code != 422 {
		t.Fatalf("limit 201: %d", w.Code)
	}
	if w := do(h.Token, "GET", "/api/v1/projects/"+h.ProjectID+"/ai-effort-inputs?from=bad", nil); w.Code != 422 {
		t.Fatalf("bad from: %d", w.Code)
	}

	// Rate unset -> labour cost / net benefit stay null (no silent zero).
	report := decode(do(h.Token, "GET", "/api/v1/enterprise/projects/"+h.ProjectID+"/ai-finops?days=30", nil))
	if report["cost_status"] != "known" || report["estimated_cost_usd"] != float64(2.5) || report["total_ai_tokens"] != float64(1000) {
		t.Fatalf("cost segment: %v", report)
	}
	if report["labor_hours"] != float64(6) || report["rework_hours"] != float64(2) || report["effort_input_count"] != float64(2) {
		t.Fatalf("labour segment: %v", report)
	}
	if report["labor_cost_usd"] != nil || report["rework_cost_usd"] != nil || report["saved_hours"] != nil || report["net_benefit_usd"] != nil || report["roi_pct"] != nil {
		t.Fatalf("unset rate must yield nulls: %v", report)
	}

	// Set rate via API.
	rateResp := do(h.Token, "PUT", "/api/v1/enterprise/projects/"+h.ProjectID+"/ai-finops/rate", map[string]any{"benefit_hourly_rate_usd": 50})
	if rateResp.Code != 200 {
		t.Fatalf("set rate: %d %s", rateResp.Code, rateResp.Body.String())
	}
	report = decode(do(h.Token, "GET", "/api/v1/enterprise/projects/"+h.ProjectID+"/ai-finops?days=30", nil))
	if report["benefit_hourly_rate_usd"] != float64(50) || report["labor_cost_usd"] != float64(300) || report["rework_cost_usd"] != float64(100) {
		t.Fatalf("rate segment: %v", report)
	}
	for _, body := range []map[string]any{{}, {"benefit_hourly_rate_usd": -1}} {
		if w := do(h.Token, "PUT", "/api/v1/enterprise/projects/"+h.ProjectID+"/ai-finops/rate", body); w.Code != 422 {
			t.Fatalf("invalid rate %v: %d", body, w.Code)
		}
	}
	if w := do(h.Token, "PUT", "/api/v1/enterprise/projects/"+h.ProjectID+"/ai-finops/rate", map[string]any{"benefit_hourly_rate_usd": nil}); w.Code != 200 || decode(w)["benefit_hourly_rate_usd"] != nil {
		t.Fatalf("clear rate: %d %s", w.Code, w.Body.String())
	}

	// List, update and delete an effort input.
	listed := do(h.Token, "GET", "/api/v1/projects/"+h.ProjectID+"/ai-effort-inputs?from="+today+"&to="+today+"&work_item_id="+h.ItemID, nil)
	if listed.Code != 200 || !strings.Contains(listed.Body.String(), first["id"].(string)) {
		t.Fatalf("list effort: %d %s", listed.Code, listed.Body.String())
	}
	updated := decode(do(h.Token, "PUT", "/api/v1/ai-effort-inputs/"+first["id"].(string), map[string]any{"hours": 5, "occurred_on": today, "source": "manual", "note": "改"}))
	if updated["hours"] != float64(5) || updated["note"] != "改" || updated["work_item_id"] != nil {
		t.Fatalf("update effort: %v", updated)
	}
	if w := do(h.Token, "DELETE", "/api/v1/ai-effort-inputs/"+first["id"].(string), nil); w.Code != 204 {
		t.Fatalf("delete effort: %d %s", w.Code, w.Body.String())
	}
	if w := do(h.Token, "DELETE", "/api/v1/ai-effort-inputs/"+first["id"].(string), nil); w.Code != 404 {
		t.Fatalf("delete missing effort: %d", w.Code)
	}
	if w := do(h.Token, "PUT", "/api/v1/ai-effort-inputs/00000000-0000-0000-0000-000000000001", map[string]any{"hours": 1, "occurred_on": today}); w.Code != 404 {
		t.Fatalf("update missing effort: %d", w.Code)
	}

	// Explicit ai_finops grant: a non-admin project owner is denied until the
	// role_permissions row exists, and view does not imply edit.
	var ownerID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),'finops-owner','finops-owner@example.test',true,'member') RETURNING id::text`).Scan(&ownerID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner')`, h.ProjectID, ownerID); err != nil {
		t.Fatal(err)
	}
	ownerToken, err := security.IssueToken(h.Server.cfg.JWTSecret, ownerID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	if w := do(ownerToken, "GET", "/api/v1/enterprise/projects/"+h.ProjectID+"/ai-finops", nil); w.Code != 403 {
		t.Fatalf("owner without grant must be 403: %d %s", w.Code, w.Body.String())
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO role_permissions(id,project_id,role,resource,action,allowed) VALUES(gen_random_uuid(),$1::uuid,'owner','ai_finops','view',true)`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	if w := do(ownerToken, "GET", "/api/v1/enterprise/projects/"+h.ProjectID+"/ai-finops", nil); w.Code != 200 {
		t.Fatalf("owner with view grant: %d %s", w.Code, w.Body.String())
	}
	if w := do(ownerToken, "PUT", "/api/v1/enterprise/projects/"+h.ProjectID+"/ai-finops/rate", map[string]any{"benefit_hourly_rate_usd": 10}); w.Code != 403 {
		t.Fatalf("view grant must not allow rate edit: %d", w.Code)
	}
	if w := do(ownerToken, "POST", "/api/v1/projects/"+h.ProjectID+"/ai-effort-inputs", map[string]any{"hours": 1, "occurred_on": today}); w.Code != 403 {
		t.Fatalf("view grant must not allow effort create: %d", w.Code)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO role_permissions(id,project_id,role,resource,action,allowed) VALUES(gen_random_uuid(),$1::uuid,'owner','ai_finops','edit',true)`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	if w := do(ownerToken, "PUT", "/api/v1/enterprise/projects/"+h.ProjectID+"/ai-finops/rate", map[string]any{"benefit_hourly_rate_usd": 10}); w.Code != 200 {
		t.Fatalf("owner with edit grant: %d %s", w.Code, w.Body.String())
	}
}

func TestAIProjectReportsPG(t *testing.T) {
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		content := `{"summary":"周期 {{period.start}}","highlights":[],"risks":[],"next_steps":[]}`
		switch {
		case strings.Contains(string(body), "AI 试点报告"):
			content = `{"summary":"试点成本状态 {{metrics.finops.cost_status}}","highlights":[],"risks":[],"next_steps":[]}`
		case strings.Contains(string(body), "迭代复盘"):
			content = `{"summary":"复盘 {{period.start}}","highlights":[],"risks":[],"next_steps":[]}`
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{"id": "fake", "choices": []any{map[string]any{"message": map[string]string{"content": content}, "finish_reason": "stop"}}, "usage": map[string]int{"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11}})
	}))
	defer upstream.Close()
	settings := openAISettings("test-key", "gpt-4o-mini", upstream.URL)
	h := newAICorePG(t, settings)
	h.setSettings(t, `{"monthly_token_budget":1000000}`)
	mux := http.NewServeMux()
	h.Server.RegisterAIRemainingRoutes(mux)
	h.Handler = mux
	ctx := context.Background()

	var sprint string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO sprints(id,project_id,name,status,start_date,end_date) VALUES(gen_random_uuid(),$1::uuid,'复盘迭代','completed','2026-11-01','2026-11-14') RETURNING id::text`, h.ProjectID).Scan(&sprint); err != nil {
		t.Fatal(err)
	}
	opts := execution.DefaultOptions("ai-report-test")
	opts.Handlers = map[execution.HandlerKey]execution.JobHandler{}
	execution.RegisterProjectReportDraftHandler(opts.Handlers, h.Server.store, settings)
	worker := execution.Worker{Pool: h.Pool, Store: h.Server.store, Options: opts}

	enqueue := func(body map[string]any) string {
		t.Helper()
		w := customFieldsRequest(h, h.Token, "POST", "/api/v1/ai/project-reports/drafts", body)
		if w.Code != 202 {
			t.Fatalf("enqueue %v: %d %s", body, w.Code, w.Body.String())
		}
		var queued map[string]any
		if err := json.Unmarshal(w.Body.Bytes(), &queued); err != nil {
			t.Fatal(err)
		}
		taskID := queued["task_id"].(string)
		if n, err := worker.PollOnce(ctx); n != 1 || err != nil {
			t.Fatalf("worker processed %d: %v", n, err)
		}
		task := customFieldsRequest(h, h.Token, "GET", "/api/v1/ai/project-reports/drafts/tasks/"+taskID+"?project_id="+h.ProjectID, nil)
		if task.Code != 200 {
			t.Fatalf("task: %d %s", task.Code, task.Body.String())
		}
		var state map[string]any
		_ = json.Unmarshal(task.Body.Bytes(), &state)
		if state["status"] != "succeeded" || state["draft_id"] == nil {
			t.Fatalf("task state: %v", state)
		}
		return state["draft_id"].(string)
	}
	draftPayload := func(draftID string) map[string]any {
		t.Helper()
		var raw []byte
		if err := h.Pool.QueryRow(ctx, `SELECT payload FROM ai_drafts WHERE id=$1::uuid`, draftID).Scan(&raw); err != nil {
			t.Fatal(err)
		}
		out := map[string]any{}
		if err := json.Unmarshal(raw, &out); err != nil {
			t.Fatal(err)
		}
		return out
	}
	metricsOf := func(payload map[string]any) map[string]any {
		t.Helper()
		metrics, ok := payload["metrics"].(map[string]any)
		if !ok {
			t.Fatalf("payload metrics missing: %v", payload)
		}
		return metrics
	}

	// 1. Pilot report with the default trailing window.
	pilotID := enqueue(map[string]any{"project_id": h.ProjectID, "report_type": "pilot"})
	pilotPayload := draftPayload(pilotID)
	pilotMetrics := metricsOf(pilotPayload)
	if pilotPayload["report_type"] != "pilot" || pilotMetrics["finops"] == nil || pilotMetrics["pilot"] == nil {
		t.Fatalf("pilot payload missing finops/pilot segments: %v", pilotPayload)
	}
	finops, _ := pilotMetrics["finops"].(map[string]any)
	if finops["cost_status"] != "no_data" || finops["estimated_cost_usd"] != nil {
		t.Fatalf("pilot finops segment: %v", finops)
	}
	pilotReport, _ := pilotMetrics["pilot"].(map[string]any)
	if pilotReport["recommendation"] == nil || pilotReport["finops"] == nil {
		t.Fatalf("pilot governance segment: %v", pilotReport)
	}

	// Review the placeholder narrative and publish the pilot report.
	review := customFieldsRequest(h, h.Token, "PUT", "/api/v1/ai/project-reports/drafts/"+pilotID, map[string]any{"expected_revision": 1, "summary": "试点成本状态 {{metrics.finops.cost_status}}"})
	if review.Code != 200 {
		t.Fatalf("review pilot: %d %s", review.Code, review.Body.String())
	}
	decision := customFieldsRequest(h, h.Token, "POST", "/api/v1/ai/project-reports/drafts/"+pilotID+"/decision", map[string]any{"expected_revision": 2, "decision": "accept", "operation_id": "pilot-report-1"})
	if decision.Code != 200 {
		t.Fatalf("decide pilot: %d %s", decision.Code, decision.Body.String())
	}
	var published string
	if err := h.Pool.QueryRow(ctx, `SELECT report_type FROM project_reports WHERE draft_id=$1::uuid`, pilotID).Scan(&published); err != nil || published != "pilot" {
		t.Fatalf("published pilot report: %q %v", published, err)
	}
	var publishedMetrics []byte
	if err := h.Pool.QueryRow(ctx, `SELECT metrics::text FROM project_reports WHERE draft_id=$1::uuid`, pilotID).Scan(&publishedMetrics); err != nil || !strings.Contains(string(publishedMetrics), `"finops"`) {
		t.Fatalf("published pilot metrics: %s %v", publishedMetrics, err)
	}

	// 2. Pilot report with explicit dates.
	explicitID := enqueue(map[string]any{"project_id": h.ProjectID, "report_type": "pilot", "date_from": "2026-11-01", "date_to": "2026-11-30"})
	explicit := draftPayload(explicitID)
	if explicit["date_from"] != "2026-11-01" || explicit["date_to"] != "2026-11-30" {
		t.Fatalf("explicit pilot window: %v %v", explicit["date_from"], explicit["date_to"])
	}

	// 3. Retrospective report from the closed sprint.
	retroID := enqueue(map[string]any{"project_id": h.ProjectID, "report_type": "retrospective", "sprint_id": sprint})
	retro := draftPayload(retroID)
	if retro["report_type"] != "retrospective" || retro["date_from"] != "2026-11-01" || retro["date_to"] != "2026-11-14" {
		t.Fatalf("retrospective payload: %v %v %v", retro["report_type"], retro["date_from"], retro["date_to"])
	}
	if metricsOf(retro)["finops"] == nil || metricsOf(retro)["sprint_history"] == nil {
		t.Fatalf("retrospective metrics: %v", metricsOf(retro))
	}

	// 4. Weekly report carries the FinOps segment.
	weeklyID := enqueue(map[string]any{"project_id": h.ProjectID, "report_type": "weekly", "date_from": "2026-11-16", "date_to": "2026-11-22"})
	weekly := draftPayload(weeklyID)
	if weekly["report_type"] != "weekly" || metricsOf(weekly)["finops"] == nil {
		t.Fatalf("weekly payload: %v", weekly)
	}
}

func TestAIReportAutomationPilotAndSprintClosedPG(t *testing.T) {
	h := wikiHarness(t)
	ctx := context.Background()
	t.Cleanup(func() {
		for _, query := range []string{
			`DELETE FROM automation_runs WHERE rule_id IN(SELECT id FROM automation_rules WHERE project_id=$1::uuid)`,
			`DELETE FROM automation_rules WHERE project_id=$1::uuid`,
			`DELETE FROM role_permissions WHERE project_id=$1::uuid`,
			`DELETE FROM ai_usage_records WHERE project_id=$1::uuid`,
			`DELETE FROM execution_jobs WHERE project_id=$1::uuid`,
			`DELETE FROM sprints WHERE project_id=$1::uuid`,
		} {
			if _, err := h.Pool.Exec(ctx, query, h.ProjectID); err != nil {
				t.Error(err)
			}
		}
	})
	// The project owner holds an explicit ai_finops view grant so the generated
	// report drafts exercise the authorized financial segment path.
	if _, err := h.Pool.Exec(ctx, `INSERT INTO role_permissions(id,project_id,role,resource,action,allowed) VALUES(gen_random_uuid(),$1::uuid,'owner','ai_finops','view',true)`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	createActiveRule := func(name, trigger, kind string) string {
		t.Helper()
		rule, err := h.Server.store.CreateAutomationRule(ctx, h.ProjectID, h.UserID, map[string]any{"name": name, "trigger": trigger, "action": "generate_ai_draft", "action_config": `{"kind":"` + kind + `"}`})
		if err != nil {
			t.Fatal(err)
		}
		var doc map[string]any
		if err := json.Unmarshal(rule, &doc); err != nil {
			t.Fatal(err)
		}
		id := doc["id"].(string)
		if _, err := h.Server.store.UpdateAutomationRule(ctx, id, map[string]any{"is_active": true}); err != nil {
			t.Fatal(err)
		}
		return id
	}

	// Wrong action_config kind for a pilot_schedule rule is rejected.
	if _, err := h.Server.store.CreateAutomationRule(ctx, h.ProjectID, h.UserID, map[string]any{"name": "bad-pilot", "trigger": "pilot_schedule", "action": "generate_ai_draft", "action_config": `{"kind":"weekly_report"}`}); err == nil {
		t.Fatal("pilot_schedule must require kind=pilot_report")
	}
	if _, err := h.Server.store.CreateAutomationRule(ctx, h.ProjectID, h.UserID, map[string]any{"name": "bad-sprint", "trigger": "sprint_closed", "action": "generate_ai_draft", "action_config": `{"kind":"retrospective"}`}); err == nil {
		t.Fatal("sprint_closed must require kind=retrospective_report")
	}

	// 1. pilot_schedule fires on the weekly tick, dedupes, and produces a pilot draft.
	createActiveRule("Pilot", "pilot_schedule", "pilot_report")
	tick := time.Date(2026, 11, 23, 9, 0, 0, 0, time.UTC)
	runTick := func() {
		t.Helper()
		tx, err := h.Pool.Begin(ctx)
		if err != nil {
			t.Fatal(err)
		}
		defer tx.Rollback(ctx)
		if _, err := scheduler.TickTx(ctx, tx, tick, 0); err != nil {
			t.Fatal(err)
		}
		if err := tx.Commit(ctx); err != nil {
			t.Fatal(err)
		}
	}
	runTick()
	if got := h.count(t, "execution_jobs", "project_id=$1::uuid AND payload->>'trigger'='pilot_schedule'", h.ProjectID); got != 1 {
		t.Fatalf("pilot jobs after first tick: %d", got)
	}
	runTick()
	if got := h.count(t, "execution_jobs", "project_id=$1::uuid AND payload->>'trigger'='pilot_schedule'", h.ProjectID); got != 1 {
		t.Fatalf("pilot jobs after second tick must stay deduped: %d", got)
	}
	executeJob := func(trigger, output string) string {
		t.Helper()
		var job, key string
		var raw []byte
		if err := h.Pool.QueryRow(ctx, `SELECT id::text,idempotency_key,payload FROM execution_jobs WHERE project_id=$1::uuid AND payload->>'trigger'=$2 ORDER BY created_at DESC LIMIT 1`, h.ProjectID, trigger).Scan(&job, &key, &raw); err != nil {
			t.Fatal(err)
		}
		tx, err := h.Pool.Begin(ctx)
		if err != nil {
			t.Fatal(err)
		}
		defer tx.Rollback(ctx)
		generate := func(_ context.Context, _ []ai.Message, _ int) (ai.Completion, error) {
			tokens := 20
			return ai.Completion{Content: output, Usage: ai.Usage{TotalTokens: &tokens}}, nil
		}
		outcome, err := h.Server.store.ExecuteAIAutomationTx(ctx, tx, job, h.ProjectID, key, raw, generate, "openai", "gpt-4o-mini")
		if err != nil || outcome.Status != "success" {
			t.Fatal(trigger, outcome, err)
		}
		if err := tx.Commit(ctx); err != nil {
			t.Fatal(err)
		}
		var draftID string
		if err := h.Pool.QueryRow(ctx, `SELECT draft_id::text FROM automation_runs WHERE job_id=$1::uuid AND status='success'`, job).Scan(&draftID); err != nil {
			t.Fatal(err)
		}
		var payload string
		if err := h.Pool.QueryRow(ctx, `SELECT payload::text FROM ai_drafts WHERE id=$1::uuid`, draftID).Scan(&payload); err != nil {
			t.Fatal(err)
		}
		return payload
	}
	pilotPayload := executeJob("pilot_schedule", `{"summary":"试点成本状态 {{metrics.finops.cost_status}}","highlights":[],"risks":[],"next_steps":[]}`)
	if !strings.Contains(pilotPayload, `"report_type":"pilot"`) || !strings.Contains(pilotPayload, `"finops"`) || !strings.Contains(pilotPayload, "试点成本状态 no_data") {
		t.Fatalf("pilot draft payload: %s", pilotPayload)
	}

	// 2. sprint_closed enqueues once per sprint and produces a retrospective draft.
	createActiveRule("Retrospective", "sprint_closed", "retrospective_report")
	var sprint string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO sprints(id,project_id,name,status,start_date,end_date) VALUES(gen_random_uuid(),$1::uuid,'迭代一','completed','2026-11-01','2026-11-14') RETURNING id::text`, h.ProjectID).Scan(&sprint); err != nil {
		t.Fatal(err)
	}
	tx, err := h.Pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	for i, want := range []int{1, 0} {
		got, err := h.Server.store.EnqueueSprintClosedAutomationTx(ctx, tx, h.ProjectID, sprint, &h.UserID)
		if err != nil || got != want {
			t.Fatalf("sprint_closed enqueue %d: got %d want %d err=%v", i, got, want, err)
		}
	}
	if err := tx.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	retroPayload := executeJob("sprint_closed", `{"summary":"复盘 {{period.start}}","highlights":[],"risks":[],"next_steps":[]}`)
	if !strings.Contains(retroPayload, `"report_type":"retrospective"`) || !strings.Contains(retroPayload, `"finops"`) || !strings.Contains(retroPayload, "复盘 2026-11-01") {
		t.Fatalf("retrospective draft payload: %s", retroPayload)
	}
}

// TestAIFinOpsStrictOrgIsolationPG proves strict organization isolation on the
// FinOps, governance pilot-report and report-draft surfaces: a cross-org member
// with explicit ai_finops grants still gets 404, while a same-org member passes.
func TestAIFinOpsStrictOrgIsolationPG(t *testing.T) {
	h := newAICorePG(t, openAISettings("", "", ""))
	mux := http.NewServeMux()
	h.Server.RegisterAIFinOpsRoutes(mux)
	h.Server.RegisterAIGovernanceRoutes(mux)
	h.Server.RegisterAIRemainingRoutes(mux)
	h.Handler = mux
	ctx := context.Background()

	var orgA, orgB string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO organizations(id,slug,name,isolation_mode,scim_enabled) VALUES(gen_random_uuid(),'guard-org-a','Guard Org A','strict',false) RETURNING id::text`).Scan(&orgA); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO organizations(id,slug,name,isolation_mode,scim_enabled) VALUES(gen_random_uuid(),'guard-org-b','Guard Org B','strict',false) RETURNING id::text`).Scan(&orgB); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE projects SET organization_id=$2::uuid WHERE id=$1::uuid`, h.ProjectID, orgB); err != nil {
		t.Fatal(err)
	}
	// The owner role on this project holds every ai_finops cell, so only the
	// strict organization boundary can refuse the cross-org caller.
	for _, action := range []string{"view", "edit", "create", "delete"} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO role_permissions(id,project_id,role,resource,action,allowed) VALUES(gen_random_uuid(),$1::uuid,'owner','ai_finops',$2,true)`, h.ProjectID, action); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO role_permissions(id,project_id,role,resource,action,allowed) VALUES(gen_random_uuid(),$1::uuid,'owner','projects','view',true)`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	seedUser := func(name, org string) (string, string) {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role,organization_id) VALUES(gen_random_uuid(),$1,$2,true,'member',$3::uuid) RETURNING id::text`, "guard-"+name, "guard-"+name+"@example.test", org).Scan(&id); err != nil {
			t.Fatal(err)
		}
		if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner')`, h.ProjectID, id); err != nil {
			t.Fatal(err)
		}
		token, err := security.IssueToken(h.Server.cfg.JWTSecret, id, 0, 60)
		if err != nil {
			t.Fatal(err)
		}
		return id, token
	}
	_, crossToken := seedUser("cross", orgA)
	_, sameToken := seedUser("same", orgB)

	today := time.Now().UTC().Format(time.DateOnly)
	adminCreate := customFieldsRequest(h, h.Token, "POST", "/api/v1/projects/"+h.ProjectID+"/ai-effort-inputs", map[string]any{"hours": 2, "occurred_on": today})
	if adminCreate.Code != 201 {
		t.Fatalf("admin create effort: %d %s", adminCreate.Code, adminCreate.Body.String())
	}
	var created map[string]any
	if err := json.Unmarshal(adminCreate.Body.Bytes(), &created); err != nil {
		t.Fatal(err)
	}
	inputID := created["id"].(string)

	crossChecks := []struct {
		method, path string
		body         any
	}{
		{"GET", "/api/v1/enterprise/projects/" + h.ProjectID + "/ai-finops", nil},
		{"PUT", "/api/v1/enterprise/projects/" + h.ProjectID + "/ai-finops/rate", map[string]any{"benefit_hourly_rate_usd": 10}},
		{"GET", "/api/v1/projects/" + h.ProjectID + "/ai-effort-inputs", nil},
		{"POST", "/api/v1/projects/" + h.ProjectID + "/ai-effort-inputs", map[string]any{"hours": 1, "occurred_on": today}},
		{"PUT", "/api/v1/ai-effort-inputs/" + inputID, map[string]any{"hours": 1, "occurred_on": today}},
		{"DELETE", "/api/v1/ai-effort-inputs/" + inputID, nil},
		{"GET", "/api/v1/ai-governance/projects/" + h.ProjectID + "/pilot-report?days=30", nil},
		{"GET", "/api/v1/ai/project-reports/drafts?project_id=" + h.ProjectID, nil},
		{"POST", "/api/v1/ai/project-reports/drafts", map[string]any{"project_id": h.ProjectID, "report_type": "pilot"}},
	}
	for _, check := range crossChecks {
		w := customFieldsRequest(h, crossToken, check.method, check.path, check.body)
		if w.Code != 404 {
			t.Fatalf("cross-org %s %s: got %d want 404 %s", check.method, check.path, w.Code, w.Body.String())
		}
	}

	// Same-org member with the explicit grants succeeds.
	if w := customFieldsRequest(h, sameToken, "GET", "/api/v1/enterprise/projects/"+h.ProjectID+"/ai-finops", nil); w.Code != 200 {
		t.Fatalf("same-org finops report: %d %s", w.Code, w.Body.String())
	}
	if w := customFieldsRequest(h, sameToken, "GET", "/api/v1/ai-governance/projects/"+h.ProjectID+"/pilot-report?days=30", nil); w.Code != 200 {
		t.Fatalf("same-org pilot report: %d %s", w.Code, w.Body.String())
	}
	if w := customFieldsRequest(h, sameToken, "GET", "/api/v1/projects/"+h.ProjectID+"/ai-effort-inputs", nil); w.Code != 200 {
		t.Fatalf("same-org effort list: %d %s", w.Code, w.Body.String())
	}
	if w := customFieldsRequest(h, sameToken, "GET", "/api/v1/ai/project-reports/drafts?project_id="+h.ProjectID, nil); w.Code != 200 {
		t.Fatalf("same-org drafts list: %d %s", w.Code, w.Body.String())
	}
}

// TestAIReportFinancialAuthPG proves the explicit ai_finops grant governs the
// financial segment of pilot reports, report generation, historical draft
// reads and published report export, while non-financial output stays intact.
func TestAIReportFinancialAuthPG(t *testing.T) {
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		content := `{"summary":"试点治理 {{metrics.pilot.recommendation}}","highlights":[],"risks":[],"next_steps":[]}`
		if strings.Contains(string(body), `"benefit_hourly_rate_usd"`) {
			content = `{"summary":"试点成本状态 {{metrics.finops.cost_status}}","highlights":[],"risks":[],"next_steps":[]}`
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{"id": "fake", "choices": []any{map[string]any{"message": map[string]string{"content": content}, "finish_reason": "stop"}}, "usage": map[string]int{"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11}})
	}))
	defer upstream.Close()
	settings := openAISettings("test-key", "gpt-4o-mini", upstream.URL)
	h := newAICorePG(t, settings)
	h.setSettings(t, `{"monthly_token_budget":1000000}`)
	mux := http.NewServeMux()
	h.Server.RegisterAIGovernanceRoutes(mux)
	h.Server.RegisterAIRemainingRoutes(mux)
	h.Handler = mux
	ctx := context.Background()

	opts := execution.DefaultOptions("ai-report-auth-test")
	opts.Handlers = map[execution.HandlerKey]execution.JobHandler{}
	execution.RegisterProjectReportDraftHandler(opts.Handlers, h.Server.store, settings)
	worker := execution.Worker{Pool: h.Pool, Store: h.Server.store, Options: opts}

	var memberID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),'report-member','report-member@example.test',true,'member') RETURNING id::text`).Scan(&memberID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'member')`, h.ProjectID, memberID); err != nil {
		t.Fatal(err)
	}
	for _, action := range []string{"view", "edit"} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO role_permissions(id,project_id,role,resource,action,allowed) VALUES(gen_random_uuid(),$1::uuid,'member','projects',$2,true)`, h.ProjectID, action); err != nil {
			t.Fatal(err)
		}
	}
	memberToken, err := security.IssueToken(h.Server.cfg.JWTSecret, memberID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}

	enqueue := func(token string, body map[string]any) (string, string) {
		t.Helper()
		w := customFieldsRequest(h, token, "POST", "/api/v1/ai/project-reports/drafts", body)
		if w.Code != 202 {
			t.Fatalf("enqueue %v: %d %s", body, w.Code, w.Body.String())
		}
		var queued map[string]any
		if err := json.Unmarshal(w.Body.Bytes(), &queued); err != nil {
			t.Fatal(err)
		}
		taskID := queued["task_id"].(string)
		if n, err := worker.PollOnce(ctx); n != 1 || err != nil {
			t.Fatalf("worker processed %d: %v", n, err)
		}
		task := customFieldsRequest(h, token, "GET", "/api/v1/ai/project-reports/drafts/tasks/"+taskID+"?project_id="+h.ProjectID, nil)
		if task.Code != 200 {
			t.Fatalf("task: %d %s", task.Code, task.Body.String())
		}
		var state map[string]any
		_ = json.Unmarshal(task.Body.Bytes(), &state)
		if state["status"] != "succeeded" || state["draft_id"] == nil {
			t.Fatalf("task state: %v", state)
		}
		return state["draft_id"].(string), taskID
	}
	draftPayload := func(draftID string) map[string]any {
		t.Helper()
		var raw []byte
		if err := h.Pool.QueryRow(ctx, `SELECT payload FROM ai_drafts WHERE id=$1::uuid`, draftID).Scan(&raw); err != nil {
			t.Fatal(err)
		}
		out := map[string]any{}
		if err := json.Unmarshal(raw, &out); err != nil {
			t.Fatal(err)
		}
		return out
	}
	metricsOf := func(payload map[string]any) map[string]any {
		t.Helper()
		metrics, ok := payload["metrics"].(map[string]any)
		if !ok {
			t.Fatalf("payload metrics missing: %v", payload)
		}
		return metrics
	}

	// Authorized admin generates and publishes a pilot report with finops.
	publishedID, _ := enqueue(h.Token, map[string]any{"project_id": h.ProjectID, "report_type": "pilot"})
	adminPayload := draftPayload(publishedID)
	if metricsOf(adminPayload)["finops"] == nil {
		t.Fatalf("admin pilot draft missing finops: %v", adminPayload)
	}
	review := customFieldsRequest(h, h.Token, "PUT", "/api/v1/ai/project-reports/drafts/"+publishedID, map[string]any{"expected_revision": 1, "summary": "试点成本状态 {{metrics.finops.cost_status}}"})
	if review.Code != 200 {
		t.Fatalf("admin review: %d %s", review.Code, review.Body.String())
	}
	decision := customFieldsRequest(h, h.Token, "POST", "/api/v1/ai/project-reports/drafts/"+publishedID+"/decision", map[string]any{"expected_revision": 2, "decision": "accept", "operation_id": "guard-report-1"})
	if decision.Code != 200 {
		t.Fatalf("admin decide: %d %s", decision.Code, decision.Body.String())
	}
	// A second pending authorized draft exercises historical draft reads/edits.
	pendingID, _ := enqueue(h.Token, map[string]any{"project_id": h.ProjectID, "report_type": "pilot"})

	// Negative: member without ai_finops sees no financial segment anywhere.
	pilot := customFieldsRequest(h, memberToken, "GET", "/api/v1/ai-governance/projects/"+h.ProjectID+"/pilot-report?days=30", nil)
	if pilot.Code != 200 {
		t.Fatalf("member pilot report: %d %s", pilot.Code, pilot.Body.String())
	}
	var pilotBody map[string]any
	if err := json.Unmarshal(pilot.Body.Bytes(), &pilotBody); err != nil {
		t.Fatal(err)
	}
	if _, ok := pilotBody["finops"]; ok {
		t.Fatalf("member pilot report leaked finops: %v", pilotBody)
	}
	if pilotBody["metrics"] == nil || pilotBody["recommendation"] == nil {
		t.Fatalf("member pilot report lost non-financial fields: %v", pilotBody)
	}
	draftsResp := customFieldsRequest(h, memberToken, "GET", "/api/v1/ai/project-reports/drafts?project_id="+h.ProjectID, nil)
	if draftsResp.Code != 200 {
		t.Fatalf("member drafts list: %d %s", draftsResp.Code, draftsResp.Body.String())
	}
	if strings.Contains(draftsResp.Body.String(), "metrics.finops") || strings.Contains(draftsResp.Body.String(), `"finops"`) {
		t.Fatalf("member drafts list leaked finops markers: %s", draftsResp.Body.String())
	}
	var drafts []map[string]any
	if err := json.Unmarshal(draftsResp.Body.Bytes(), &drafts); err != nil {
		t.Fatal(err)
	}
	found := false
	for _, row := range drafts {
		if row["id"] == pendingID {
			found = true
			payload, _ := row["payload"].(map[string]any)
			metrics := metricsOf(payload)
			if metrics["finops"] != nil {
				t.Fatalf("member draft read leaked finops: %v", metrics)
			}
			pilotSeg, _ := metrics["pilot"].(map[string]any)
			if pilotSeg["finops"] != nil || pilotSeg["recommendation"] == nil {
				t.Fatalf("member draft read pilot segment: %v", pilotSeg)
			}
		}
	}
	if !found {
		t.Fatalf("pending draft %s not listed: %v", pendingID, drafts)
	}
	exportResp := customFieldsRequest(h, memberToken, "GET", "/api/v1/ai/project-reports?project_id="+h.ProjectID, nil)
	if exportResp.Code != 200 {
		t.Fatalf("member export: %d %s", exportResp.Code, exportResp.Body.String())
	}
	if strings.Contains(exportResp.Body.String(), "metrics.finops") || strings.Contains(exportResp.Body.String(), `"finops"`) {
		t.Fatalf("member export leaked finops markers: %s", exportResp.Body.String())
	}
	var published []map[string]any
	if err := json.Unmarshal(exportResp.Body.Bytes(), &published); err != nil {
		t.Fatal(err)
	}
	if len(published) == 0 {
		t.Fatal("expected published report row")
	}
	pubMetrics, _ := published[0]["metrics"].(map[string]any)
	if pubMetrics["finops"] != nil {
		t.Fatalf("member export leaked finops: %v", pubMetrics)
	}
	if pilotSeg, _ := pubMetrics["pilot"].(map[string]any); pilotSeg["finops"] != nil {
		t.Fatalf("member export leaked pilot finops: %v", pilotSeg)
	}
	// Member cannot review the pending authorized draft using a financial placeholder.
	badReview := customFieldsRequest(h, memberToken, "PUT", "/api/v1/ai/project-reports/drafts/"+pendingID, map[string]any{"expected_revision": 1, "summary": "试点成本状态 {{metrics.finops.cost_status}}"})
	if badReview.Code != 422 {
		t.Fatalf("member financial placeholder review: got %d %s", badReview.Code, badReview.Body.String())
	}
	goodReview := customFieldsRequest(h, memberToken, "PUT", "/api/v1/ai/project-reports/drafts/"+pendingID, map[string]any{"expected_revision": 1, "summary": "试点报告 {{period.start}}"})
	if goodReview.Code != 200 || strings.Contains(goodReview.Body.String(), `"finops"`) {
		t.Fatalf("member non-financial review: %d %s", goodReview.Code, goodReview.Body.String())
	}
	// Member generation succeeds without financial data in the stored payload.
	memberDraft, _ := enqueue(memberToken, map[string]any{"project_id": h.ProjectID, "report_type": "pilot"})
	memberPayload := draftPayload(memberDraft)
	if metricsOf(memberPayload)["finops"] != nil {
		t.Fatalf("member generated draft leaked finops: %v", memberPayload)
	}
	if pilotSeg, _ := metricsOf(memberPayload)["pilot"].(map[string]any); pilotSeg["finops"] != nil || pilotSeg["recommendation"] == nil {
		t.Fatalf("member generated pilot segment: %v", pilotSeg)
	}
	narrative, _ := memberPayload["narrative"].(map[string]any)
	if summary, _ := narrative["summary"].(string); !strings.Contains(summary, "试点治理") {
		t.Fatalf("member generation narrative: %v", narrative)
	}

	// Positive: once granted ai_finops view, the same member sees finops.
	if _, err := h.Pool.Exec(ctx, `INSERT INTO role_permissions(id,project_id,role,resource,action,allowed) VALUES(gen_random_uuid(),$1::uuid,'member','ai_finops','view',true)`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	pilotGranted := customFieldsRequest(h, memberToken, "GET", "/api/v1/ai-governance/projects/"+h.ProjectID+"/pilot-report?days=30", nil)
	if pilotGranted.Code != 200 {
		t.Fatalf("granted pilot report: %d %s", pilotGranted.Code, pilotGranted.Body.String())
	}
	var grantedBody map[string]any
	if err := json.Unmarshal(pilotGranted.Body.Bytes(), &grantedBody); err != nil {
		t.Fatal(err)
	}
	if grantedBody["finops"] == nil {
		t.Fatalf("granted pilot report missing finops: %v", grantedBody)
	}
	draftsGranted := customFieldsRequest(h, memberToken, "GET", "/api/v1/ai/project-reports/drafts?project_id="+h.ProjectID, nil)
	if draftsGranted.Code != 200 {
		t.Fatalf("granted drafts: %d %s", draftsGranted.Code, draftsGranted.Body.String())
	}
	if !strings.Contains(draftsGranted.Body.String(), `"finops"`) {
		t.Fatalf("granted draft read missing finops: %s", draftsGranted.Body.String())
	}
	exportGranted := customFieldsRequest(h, memberToken, "GET", "/api/v1/ai/project-reports?project_id="+h.ProjectID, nil)
	if exportGranted.Code != 200 || !strings.Contains(exportGranted.Body.String(), `"finops"`) {
		t.Fatalf("granted export missing finops: %d %s", exportGranted.Code, exportGranted.Body.String())
	}
	grantedDraft, _ := enqueue(memberToken, map[string]any{"project_id": h.ProjectID, "report_type": "pilot"})
	if metricsOf(draftPayload(grantedDraft))["finops"] == nil {
		t.Fatalf("granted generated draft missing finops: %v", draftPayload(grantedDraft))
	}
}
