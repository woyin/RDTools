package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

func TestE10CodingPlanPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	ctx := context.Background()
	suffix := harnessSuffix(t)
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/v1/ai-governance/work-items/{work_item_id}/coding-plan", h.Server.codingPlan)
	mux.HandleFunc("POST /api/v1/projects/{project_id}/coding-agent-runs", func(w http.ResponseWriter, r *http.Request) {
		h.Server.createAgentRun(w, r, true, []CodingAgentInfo{{Name: "test", Transport: "stdio", Enabled: true, Default: true}})
	})
	h.Handler = mux

	var outsider string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role)
		VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"e10-out-"+suffix, "e10-out-"+suffix+"@example.test").Scan(&outsider); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		cleanup := context.Background()
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM run_events WHERE run_id IN (SELECT id FROM coding_agent_runs WHERE project_id=$1::uuid)`, h.ProjectID)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM execution_jobs WHERE coding_run_id IN (SELECT id FROM coding_agent_runs WHERE project_id=$1::uuid)`, h.ProjectID)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM coding_agent_runs WHERE project_id=$1::uuid`, h.ProjectID)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM repositories WHERE project_id=$1::uuid`, h.ProjectID)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM users WHERE id=$1::uuid`, outsider)
	})
	outsiderToken, err := security.IssueToken("ai-draft-test-secret", outsider, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	get := func(token string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("GET", "/api/v1/ai-governance/work-items/"+h.ItemID+"/coding-plan", nil)
		if token != "" {
			r.Header.Set("Authorization", "Bearer "+token)
		}
		w := httptest.NewRecorder()
		h.Handler.ServeHTTP(w, r)
		return w
	}
	if w := get(""); w.Code != http.StatusUnauthorized {
		t.Fatalf("missing auth: %d %s", w.Code, w.Body.String())
	}
	if w := get(outsiderToken); w.Code != http.StatusForbidden && w.Code != http.StatusNotFound {
		t.Fatalf("outsider must not read plan: %d %s", w.Code, w.Body.String())
	}
	bad := httptest.NewRequest("GET", "/api/v1/ai-governance/work-items/not-a-uuid/coding-plan", nil)
	bad.Header.Set("Authorization", "Bearer "+h.Token)
	badW := httptest.NewRecorder()
	h.Handler.ServeHTTP(badW, bad)
	if badW.Code != http.StatusUnprocessableEntity {
		t.Fatalf("invalid work item id: %d %s", badW.Code, badW.Body.String())
	}

	w := get(h.Token)
	if w.Code != http.StatusOK {
		t.Fatalf("incomplete plan: %d %s", w.Code, w.Body.String())
	}
	var incomplete map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &incomplete); err != nil {
		t.Fatal(err)
	}
	if incomplete["ready"] != false || incomplete["status"] != "blocked" {
		t.Fatalf("expected blocked plan, got %v", incomplete)
	}
	blockers, _ := incomplete["blockers"].([]any)
	if len(blockers) == 0 {
		t.Fatalf("expected blockers for missing spec/repo/DoD: %v", incomplete)
	}
	if incomplete["requires_approval"] != true || incomplete["auto_execute"] != false {
		t.Fatalf("plan must require approval and never auto execute: %v", incomplete)
	}
	if got := h.count(t, "coding_agent_runs", "work_item_id=$1::uuid", h.ItemID); got != 0 {
		t.Fatalf("GET coding-plan executed a run: %d", got)
	}

	var repoID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO repositories (id, project_id, name, url, default_branch)
		VALUES (gen_random_uuid(), $1::uuid, 'e10-repo', 'https://example.test/e10.git', 'main') RETURNING id::text`,
		h.ProjectID).Scan(&repoID); err != nil {
		t.Fatal(err)
	}
	const secret = "E10_SUPER_SECRET_TOKEN"
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET description=$2, acceptance_criteria=$3, execution_constraints=$4 WHERE id=$1::uuid`,
		h.ItemID, "实现编码计划 password="+secret, "验收标准：返回任务计划 password="+secret, "不得访问外部服务 password="+secret); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_spec_gates
		(work_item_id, project_id, problem_statement, acceptance_criteria, non_goals, success_metrics, context_links, ai_involvement, ai_tool_used, human_reviewed_by, human_reviewed_at, confirmed_by, confirmed_at)
		VALUES ($1::uuid, $2::uuid, '生成有界可审阅编码计划', '计划包含目标、约束、测试与验收', '不自动执行编码任务', '阻塞项可追踪', '["https://wiki.example.test/e10"]'::jsonb, 'assisted', 'pi', $3::uuid, now(), $3::uuid, now())`,
		h.ItemID, h.ProjectID, h.UserID); err != nil {
		t.Fatal(err)
	}
	var beforeReview struct {
		Ready bool `json:"ready"`
		Draft struct {
			Payload struct {
				RepositoryID *string `json:"repository_id"`
			} `json:"payload"`
		} `json:"draft"`
	}
	if err := json.Unmarshal(get(h.Token).Body.Bytes(), &beforeReview); err != nil || !beforeReview.Ready {
		t.Errorf("completed spec must allow planning before DoD: %v", err)
	}
	var second string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO repositories(id,project_id,name,url,default_branch) VALUES(gen_random_uuid(),$1,'second','https://example.test/second.git','main') RETURNING id::text`, h.ProjectID).Scan(&second); err != nil {
		t.Fatal(err)
	}
	beforeReview.Draft.Payload.RepositoryID = nil
	if err := json.Unmarshal(get(h.Token).Body.Bytes(), &beforeReview); err != nil || beforeReview.Draft.Payload.RepositoryID != nil {
		t.Errorf("multiple repositories require explicit selection: %v", err)
	}
	if _, err := h.Pool.Exec(ctx, `DELETE FROM repositories WHERE id=$1`, second); err != nil {
		t.Fatal(err)
	}
	for _, check := range []struct {
		key, seenRed string
	}{
		{"independent_code_review", ""},
		{"independent_seen_red_test", "commit:seen-red"},
		{"contract_verified", ""},
	} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_dod_checks
			(id, project_id, work_item_id, clause_key, status, author_id, verifier_id, seen_red_ref)
			VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3, 'passed', $4::uuid, $5::uuid, $6)`,
			h.ProjectID, h.ItemID, check.key, h.UserID, outsider, check.seenRed); err != nil {
			t.Fatal(err)
		}
	}

	w = get(h.Token)
	if w.Code != http.StatusOK {
		t.Fatalf("complete plan: %d %s", w.Code, w.Body.String())
	}
	bodyText := w.Body.String()
	if strings.Contains(bodyText, secret) {
		t.Fatalf("coding plan leaked secret: %s", bodyText)
	}
	var complete struct {
		WorkItemID       string           `json:"work_item_id"`
		ProjectID        string           `json:"project_id"`
		Ready            bool             `json:"ready"`
		Status           string           `json:"status"`
		RequiresApproval bool             `json:"requires_approval"`
		AutoExecute      bool             `json:"auto_execute"`
		Blockers         []any            `json:"blockers"`
		Objective        string           `json:"objective"`
		Constraints      []string         `json:"constraints"`
		Tests            []string         `json:"tests"`
		Acceptance       []string         `json:"acceptance"`
		Tasks            []map[string]any `json:"tasks"`
		Draft            struct {
			Method           string         `json:"method"`
			Endpoint         string         `json:"endpoint"`
			Valid            bool           `json:"valid"`
			RequiresApproval bool           `json:"requires_approval"`
			Executed         bool           `json:"executed"`
			Payload          map[string]any `json:"payload"`
		} `json:"draft"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &complete); err != nil {
		t.Fatal(err)
	}
	if !complete.Ready || complete.Status != "ready_for_review" || len(complete.Blockers) != 0 {
		t.Fatalf("expected ready plan, got %s", bodyText)
	}
	if complete.WorkItemID != h.ItemID || complete.ProjectID != h.ProjectID {
		t.Fatalf("identity mismatch: %+v", complete)
	}
	if complete.Objective == "" || len(complete.Constraints) == 0 || len(complete.Tests) == 0 || len(complete.Acceptance) == 0 {
		t.Fatalf("plan missing objective/constraints/tests/acceptance: %+v", complete)
	}
	if len(complete.Tasks) == 0 || len(complete.Tasks) > 8 {
		t.Fatalf("tasks must be bounded 1..8, got %d", len(complete.Tasks))
	}
	if !complete.RequiresApproval || complete.AutoExecute || !complete.Draft.RequiresApproval || complete.Draft.Executed || !complete.Draft.Valid {
		t.Fatalf("approval/execution flags invalid: %+v", complete)
	}
	if complete.Draft.Method != "POST" || !strings.Contains(complete.Draft.Endpoint, "/coding-agent-runs") {
		t.Fatalf("draft endpoint invalid: %+v", complete.Draft)
	}
	payload := complete.Draft.Payload
	for _, key := range []string{"skip_approval", "auto_approve", "approved"} {
		if _, exists := payload[key]; exists {
			t.Fatalf("draft payload must not bypass approval: %v", payload)
		}
	}
	if payload["work_item_id"] != h.ItemID || payload["project_id"] != h.ProjectID || payload["repository_id"] != repoID {
		t.Fatalf("draft binding invalid: %v", payload)
	}
	prompt, _ := payload["prompt"].(string)
	if strings.TrimSpace(prompt) == "" || len([]rune(prompt)) > 20000 {
		t.Fatalf("draft prompt invalid length=%d", len([]rune(prompt)))
	}
	for _, marker := range []string{"任务目标", "约束", "测试", "验收", "审批"} {
		if !strings.Contains(prompt, marker) {
			t.Fatalf("draft prompt missing %q: %s", marker, prompt)
		}
	}
	if payload["timeout_seconds"] != float64(1800) {
		t.Fatalf("unexpected timeout: %v", payload["timeout_seconds"])
	}
	if got := h.count(t, "coding_agent_runs", "work_item_id=$1::uuid", h.ItemID); got != 0 {
		t.Fatalf("GET coding-plan must not execute, rows=%d", got)
	}
	postBody, _ := json.Marshal(payload)
	req := httptest.NewRequest("POST", "/api/v1/projects/"+h.ProjectID+"/coding-agent-runs", strings.NewReader(string(postBody)))
	req.Header.Set("Authorization", "Bearer "+h.Token)
	req.Header.Set("Content-Type", "application/json")
	postW := httptest.NewRecorder()
	h.Handler.ServeHTTP(postW, req)
	if postW.Code != http.StatusCreated {
		t.Fatalf("draft payload rejected by coding-agent-runs: %d %s", postW.Code, postW.Body.String())
	}
	var run map[string]any
	if err := json.Unmarshal(postW.Body.Bytes(), &run); err != nil {
		t.Fatal(err)
	}
	if run["status"] != "pending" || run["work_item_id"] != h.ItemID {
		t.Fatalf("unexpected created run: %v", run)
	}
}
